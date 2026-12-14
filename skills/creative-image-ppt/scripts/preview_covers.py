#!/usr/bin/env python3
"""Create a local review sheet with original PNGs. Order follows the command line."""
import argparse
import base64
import html
from pathlib import Path
import sys
import zlib
from check_image_deck import png_size, sha

TEMPLATE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>封面对照</title><style>
body{margin:0;background:#faf9f7;color:#252a31;font:16px/1.5 system-ui,sans-serif}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:24px 16px;max-width:1340px;margin:auto;padding:24px}
button{font:inherit;color:inherit;cursor:pointer;background:none;padding:0;border:0}
main button{text-align:left;min-width:0;overflow-wrap:anywhere}
main img{display:block;width:100%;height:auto;object-fit:contain;margin-bottom:8px}
b{display:inline-block;color:#865539;margin-right:10px}
dialog{padding:12px;max-width:95vw;border:none;background:#faf9f7}
dialog::backdrop{background:#0a1222cc}
dialog img{display:block;max-width:92vw;max-height:81vh;margin:auto}
nav{display:flex;align-items:center;gap:16px;padding:12px 0 0}
output{flex:1;overflow-wrap:anywhere}
@media(max-width:600px){main{padding:12px}nav{gap:8px;font-size:13px}}
</style><main>__ITEMS__</main>
<dialog><img alt="封面预览"><nav><output></output>
<button id="prev">上一张</button><button id="next">下一张</button>
<button id="dismiss">关闭</button></nav></dialog>
<script>
const list=Array.from(document.querySelectorAll('main button'));
const box=document.querySelector('dialog'), large=box.querySelector('img');
let pos=0;
function show(n){
 pos=(n+list.length)%list.length;
 const src=list[pos].querySelector('img');
 large.src=src.src;
 large.alt=src.alt;
 box.querySelector('output').textContent=(pos+1)+' / '+list.length+'　'+src.alt;
 if(!box.open)box.showModal();
}
list.forEach((item,i)=>item.onclick=()=>show(i));
document.querySelector('#prev').onclick=()=>show(pos-1);
document.querySelector('#next').onclick=()=>show(pos+1);
document.querySelector('#dismiss').onclick=()=>box.close();
box.addEventListener('keydown',event=>{
 if(event.key==='ArrowRight')show(pos+1);
 if(event.key==='ArrowLeft')show(pos-1);
});
</script></html>"""


def check_chunks(data):
    offset = 8
    pixels = False
    while offset + 12 <= len(data):
        length = int.from_bytes(data[offset:offset+4], "big")
        end = offset + length + 8
        if end + 4 > len(data):
            raise ValueError("PNG chunk truncated")
        chunk = data[offset+4:end]
        if zlib.crc32(chunk) != int.from_bytes(data[end:end+4], "big"):
            raise ValueError("PNG checksum error")
        tag = chunk[:4]
        if tag == b"IDAT" and length:
            pixels = True
        if tag == b"IEND":
            if pixels and length == 0 and end + 4 == len(data):
                return
            break
        offset = end + 4
    raise ValueError("Incomplete PNG")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path, nargs="+", help="Ordered PNG files")
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--label", action="append", help="One per image, in order")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".html":
        parser.error("Output must be a new .html file")
    labels = args.label or [p.stem for p in args.images]
    if len(labels) != len(args.images) or any(not s.strip() for s in labels):
        parser.error("Supply one non-empty label per image")
    if len(set(labels)) != len(labels):
        parser.error("Use distinct --label values for different versions of the same image")
    items = []
    seen = {}
    sizes = set()
    try:
        for n, (path, title) in enumerate(zip(args.images, labels), 1):
            data = path.read_bytes()
            size = png_size(data)
            check_chunks(data)
            sizes.add(size)
            key = sha(data)
            if key in seen:
                print(f"Identical image content: {seen[key]} and {n}", file=sys.stderr)
            seen[key] = n
            name = html.escape(title)
            payload = base64.b64encode(data).decode("ascii")
            items.append(f'<button><img src="data:image/png;base64,{payload}" alt="{name}">'
                         f'<b>{n:02d}</b>{name}</button>')
        if len(sizes) > 1:
            print("Mixed PNG sizes: check aspect ratios before comparing.", file=sys.stderr)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as out:
            out.write(TEMPLATE.replace("__ITEMS__", "".join(items)))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"{len(items)} covers: {args.output}")


if __name__ == "__main__":
    main()
