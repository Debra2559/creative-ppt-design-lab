#!/usr/bin/env python3
"""Validate a full-page-PNG PPTX against an ordered delivery manifest.

Standard library only. This checks packaging and geometry, not OCR or aesthetics.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path
import posixpath
import struct
from urllib.parse import unquote
import xml.etree.ElementTree as ET
import zipfile


NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def local_file(base, value):
    require(isinstance(value, str) and bool(value.strip()), "Expected a nonempty file path")
    result = (base / value).resolve()
    require(result.is_file(), f"Missing file: {result}")
    return result


def png_size(data):
    require(len(data) >= 33 and data[:8] == b"\x89PNG\r\n\x1a\n", "Expected real PNG bytes")
    require(data[12:16] == b"IHDR", "PNG has no leading IHDR chunk")
    width, height = struct.unpack(">II", data[16:24])
    require(width > 0 and height > 0, "PNG dimensions must be positive")
    return width, height


def relationships(package, part):
    folder, name = posixpath.split(part)
    rel_part = posixpath.join(folder, "_rels", name + ".rels")
    root = ET.fromstring(package.read(rel_part))
    return {r.attrib["Id"]: r.attrib for r in root.findall("pr:Relationship", NS)}


def internal_target(part, relation):
    require(relation.get("TargetMode", "Internal") != "External", "External image/slide is not embedded")
    target = unquote(relation["Target"])
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    return posixpath.normpath(posixpath.join(posixpath.dirname(part), target))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def validate(manifest_path):
    manifest_path = Path(manifest_path).resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(isinstance(manifest, dict), "Manifest must be an object")
    canvas = manifest.get("canvas")
    require(isinstance(canvas, list) and len(canvas) == 2, "canvas must be [width, height]")
    require(all(type(n) is int and n > 0 for n in canvas), "Invalid canvas dimensions")
    pages = manifest.get("pages")
    require(isinstance(pages, list) and len(pages) > 0, "pages must contain the formal slide order")
    base = manifest_path.parent
    expected = []
    for index, page in enumerate(pages, 1):
        require(isinstance(page, dict), f"Page {index}: expected an object")
        source = local_file(base, page.get("file"))
        data = source.read_bytes()
        require(png_size(data) == tuple(canvas), f"Page {index}: PNG size differs from canvas")
        expected.append((source, sha(data)))

    preserved = manifest.get("preserved_assets", [])
    require(isinstance(preserved, list), "preserved_assets must be a list")
    for item in preserved:
        require(isinstance(item, dict), "Invalid preserved asset record")
        current = local_file(base, item.get("file"))
        reference = local_file(base, item.get("reference_file"))
        require(sha(current.read_bytes()) == sha(reference.read_bytes()), f"Approved asset changed: {current.name}")

    deck_path = local_file(base, manifest.get("pptx"))
    checked = []
    with zipfile.ZipFile(deck_path) as package:
        require(package.testzip() is None, "PPTX ZIP checksum failed")
        presentation_part = "ppt/presentation.xml"
        presentation = ET.fromstring(package.read(presentation_part))
        size = presentation.find("p:sldSz", NS)
        require(size is not None, "Presentation size is missing")
        slide_width, slide_height = int(size.attrib["cx"]), int(size.attrib["cy"])
        require(slide_width > 0 and slide_height > 0, "Presentation size must be positive")
        require(math.isclose(slide_width / slide_height, canvas[0] / canvas[1], rel_tol=1e-6), "Slide aspect ratio differs from PNG canvas")
        slide_ids = presentation.findall("p:sldIdLst/p:sldId", NS)
        require(len(slide_ids) == len(expected), "PPTX slide count differs from manifest")
        deck_rels = relationships(package, presentation_part)
        for index, (slide_id, (source, expected_hash)) in enumerate(zip(slide_ids, expected), 1):
            relation = deck_rels[slide_id.attrib[f"{{{NS['r']}}}id"]]
            require(relation.get("Type", "").endswith("/slide"), f"Page {index}: invalid slide relation")
            slide_part = internal_target(presentation_part, relation)
            slide = ET.fromstring(package.read(slide_part))
            pictures = slide.findall(".//p:pic", NS)
            require(len(pictures) == 1, f"Page {index}: expected exactly one picture")
            require(not slide.findall(".//p:sp", NS) and not slide.findall(".//p:graphicFrame", NS), f"Page {index}: native objects found; use mixed-deck validation")
            picture = pictures[0]
            blip = picture.find("p:blipFill/a:blip", NS)
            require(blip is not None and f"{{{NS['r']}}}embed" in blip.attrib, f"Page {index}: image is not embedded")
            image_rel = relationships(package, slide_part)[blip.attrib[f"{{{NS['r']}}}embed"]]
            require(image_rel.get("Type", "").endswith("/image"), f"Page {index}: invalid image relation")
            image_part = internal_target(slide_part, image_rel)
            embedded = package.read(image_part)
            require(png_size(embedded) == tuple(canvas), f"Page {index}: embedded image dimensions differ")
            require(sha(embedded) == expected_hash, f"Page {index}: wrong image/order or re-encoded source; inspect actual export")
            transform = picture.find("p:spPr/a:xfrm", NS)
            require(transform is not None, f"Page {index}: missing image geometry")
            require(int(transform.get("rot", "0")) == 0 and transform.get("flipH", "0") in ("0", "false") and transform.get("flipV", "0") in ("0", "false"), f"Page {index}: image rotated or mirrored")
            offset = transform.find("a:off", NS)
            extent = transform.find("a:ext", NS)
            require(offset is not None and extent is not None, f"Page {index}: incomplete image geometry")
            require(abs(int(offset.attrib["x"])) <= 1 and abs(int(offset.attrib["y"])) <= 1, f"Page {index}: image is not at slide origin")
            require(abs(int(extent.attrib["cx"]) - slide_width) <= 1 and abs(int(extent.attrib["cy"]) - slide_height) <= 1, f"Page {index}: image does not fill slide without stretching")
            for crop_path in ("p:blipFill/a:srcRect", "p:blipFill/a:stretch/a:fillRect"):
                crop = picture.find(crop_path, NS)
                if crop is not None:
                    require(all(int(crop.get(k, "0")) == 0 for k in ("l", "t", "r", "b")), f"Page {index}: unexpected image crop")
            checked.append({"page": index, "file": source.name, "sha256": expected_hash})
    return {"status": "passed", "pptx": str(deck_path), "canvas": canvas, "pages": checked, "preserved_assets_checked": len(preserved), "scope": "Packaging and geometry only; visual review and actual rendering are separate"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        report = validate(args.manifest)
        code = 0
    except (ValueError, OSError, KeyError, TypeError, struct.error, ET.ParseError, zipfile.BadZipFile) as error:
        report = {"status": "failed", "manifest": str(args.manifest.resolve()), "error": str(error)}
        code = 1
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text + "\n", encoding="utf-8")
    print(text)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
