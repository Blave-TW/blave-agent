// 選單列圖示(shell/assets/trayTemplate.png 與 @2x):鎖設計師 spec-desktop-006 §2.3 的數字(尺寸同 update-experience-v2 §6)。
// 兩張都從母檔向量 .claude/brand-assets/mark.svg 的 path 重新點陣化(不是互相縮放):
//   1x 18×18,translate(1,-1) scale(0.0888889) → 字形 16×12,上 / 下 3 / 3,左 / 右 1 / 1
//   2x 36×36,translate(2,-2) scale(0.1777778) → 字形 32×24(1x 的精確兩倍),上 / 下 6 / 6,左 / 右 2 / 2
// 純 bbox 置中:09-24 截圖量到抬 1px 會比電池／Wi-Fi 底邊高,見 spec-desktop-006。
// 2x 的產法(web venv 有 cairosvg):把 path 包進 <svg width="36" height="36" viewBox="0 0 36 36"><path transform="translate(2,-2) scale(0.1777778)" d="…" fill="#000"/></svg>,
//   然後 ~/.local/share/virtualenvs/web-SVY6yWQL/bin/python -m cairosvg tray2x.svg -o shell/assets/trayTemplate@2x.png(1x 是 0.0.5 用 headless Chromium 出的,沒重出)
// template 圖的前提:只有黑色 + alpha(macOS 依選單列明暗上色),檔名 *Template.png。
// 不靠 npm 套件:用 zlib 解 PNG(8-bit RGBA、不交錯),逐列反 filter 後找 alpha > 0 的外框。
// 跑法:node tests/check_shell_tray_icon.js
const fs = require("fs"), path = require("path"), zlib = require("zlib");
let red = 0; const ok = (n, c) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) red++; };

function readPng(file) {
  const d = Buffer.isBuffer(file) ? file : fs.readFileSync(file);   // 檔名,或 .ico 裡切出來的那一段 PNG
  if (d.readUInt32BE(0) !== 0x89504e47) throw new Error("not a PNG: " + file);
  let p = 8, w = 0, h = 0, depth = 0, ctype = 0, inter = 0; const idat = [];
  while (p < d.length) {
    const len = d.readUInt32BE(p), type = d.toString("ascii", p + 4, p + 8), body = d.subarray(p + 8, p + 8 + len);
    if (type === "IHDR") { w = body.readUInt32BE(0); h = body.readUInt32BE(4); depth = body[8]; ctype = body[9]; inter = body[12]; }
    else if (type === "IDAT") idat.push(body);
    else if (type === "IEND") break;
    p += 12 + len;
  }
  if (depth !== 8 || ctype !== 6 || inter !== 0) throw new Error("expect 8-bit RGBA non-interlaced: " + file);
  const raw = zlib.inflateSync(Buffer.concat(idat)), bpp = 4, stride = w * bpp, px = Buffer.alloc(h * stride);
  for (let y = 0; y < h; y++) {
    const f = raw[y * (stride + 1)], src = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1));
    for (let x = 0; x < stride; x++) {
      const a = x >= bpp ? px[y * stride + x - bpp] : 0, b = y ? px[(y - 1) * stride + x] : 0, c = x >= bpp && y ? px[(y - 1) * stride + x - bpp] : 0;
      const pa = Math.abs(b - c), pb = Math.abs(a - c), pc = Math.abs(a + b - 2 * c);
      const pred = f === 0 ? 0 : f === 1 ? a : f === 2 ? b : f === 3 ? (a + b) >> 1 : pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
      px[y * stride + x] = (src[x] + pred) & 255;
    }
  }
  return { w, h, px };
}
function bbox({ w, h, px }) {
  let top = h, bottom = -1, left = w, right = -1, onlyBlack = true;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = (y * w + x) * 4;
    if (!px[i + 3]) continue;
    if (px[i] || px[i + 1] || px[i + 2]) onlyBlack = false;
    top = Math.min(top, y); bottom = Math.max(bottom, y); left = Math.min(left, x); right = Math.max(right, x);
  }
  return { top, bottom: h - 1 - bottom, left, right: w - 1 - right, onlyBlack, empty: bottom < 0 };
}
const dir = path.join(__dirname, "..", "shell", "assets");
const SPEC = [["trayTemplate.png", 18, { w: 16, h: 12, top: 3, bottom: 3, left: 1, right: 1 }], ["trayTemplate@2x.png", 36, { w: 32, h: 24, top: 6, bottom: 6, left: 2, right: 2 }]];
SPEC.forEach(([f, size, want]) => {
  const img = readPng(path.join(dir, f)), b = bbox(img), gw = size - b.left - b.right, gh = size - b.top - b.bottom;
  ok(f + ":畫布 " + size + "×" + size + "、有字形、只有黑色 + alpha(template 圖)", img.w === size && img.h === size && !b.empty && b.onlyBlack);
  ok(f + ":字形 " + gw + "×" + gh + "(要 " + want.w + "×" + want.h + ")", gw === want.w && gh === want.h);
  ok(f + ":留白 上 " + b.top + " / 下 " + b.bottom + " / 左 " + b.left + " / 右 " + b.right + "(要 " + [want.top, want.bottom, want.left, want.right].join(" / ") + ")",
    b.top === want.top && b.bottom === want.bottom && b.left === want.left && b.right === want.right);
});
/* 形狀探針(稽核的測試缺口 ①:只鎖外框的話,一張純色矩形也會全綠)。取字形語意上必然的三點:
   左上是負空間(浪之上)必須透明;右上那座塔必須不透明;下半實心帶必須不透明。座標是 1x,2x 取兩倍 */
const PROBES = [[[3, 4], 0], [[14, 5], 255], [[9, 13], 255], [[2, 12], 255]];
SPEC.forEach(([f, size]) => {
  const img = readPng(path.join(dir, f)), k = size / 18;
  const miss = PROBES.filter(([[x, y], want]) => { const a = img.px[((y * k) * img.w + x * k) * 4 + 3]; return want === 0 ? a !== 0 : a < 200; });
  ok(f + ":形狀探針(左上負空間透明、右上塔與下半實心帶不透明)" + (miss.length ? ":" + JSON.stringify(miss.map((m) => m[0])) : ""), miss.length === 0);
});
ok("main.js 用的就是這兩張 template 檔名(Template 結尾 = macOS 自動上色)與兩個 .ico", /const f = WIN \? \(alert \? "tray-alert\.ico" : "tray\.ico"\) : alert \? "trayAlertTemplate\.png" : "trayTemplate\.png";\n\s*const img = nativeImage\.createFromPath\(path\.join\(__dirname, "assets", f\)\);/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8")));
/* 加點那張(spec halt-silent-b §5 素材規格):macOS 18 pt 畫布、直徑 7 pt 的點貼齊右上角(不超出)、點外 1 pt 挖成透明;點以外的 logo 跟一般那張逐像素相同。
   Windows .ico 三個尺寸 16／24／32,點直徑 6／9／12、#d94f5c(= main.css --color-red)、縫 1／1.5／2 px。產法:用一般那張疊上去(只改點與縫的範圍) */
const circ = (x, y, cx, cy, r) => (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2;
[["trayAlertTemplate.png", "trayTemplate.png", 18], ["trayAlertTemplate@2x.png", "trayTemplate@2x.png", 36]].forEach(([f, base, size]) => {
  const a = readPng(path.join(dir, f)), b = readPng(path.join(dir, base)), k = size / 18, r = 3.5 * k, cx = size - r, cy = r, gap = 1 * k;
  let onlyBlack = true, dotOk = true, gapOk = true, restSame = true;
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const i = (y * size + x) * 4, d = circ(x, y, cx, cy, r);
    if (a.px[i + 3] && (a.px[i] || a.px[i + 1] || a.px[i + 2])) onlyBlack = false;
    if (Math.sqrt(d) <= r - 1 && a.px[i + 3] !== 255) dotOk = false;   // 點的內部不透明
    if (Math.sqrt(d) >= r + 1 && Math.sqrt(d) <= r + gap - 1 && a.px[i + 3] !== 0) gapOk = false;   // 縫的中段透明(邊緣有反鋸齒)
    if (Math.sqrt(d) > r + gap + 1 && a.px[i + 3] !== b.px[i + 3]) restSame = false;
  }
  ok(f + ":畫布 " + size + "×" + size + "、只有黑色 + alpha(template 圖)", a.w === size && a.h === size && onlyBlack);
  ok(f + ":點直徑 7 pt 貼齊右上角(點內不透明、右上角那一格有點)", dotOk && a.px[((Math.floor(cy)) * size + size - 1) * 4 + 3] > 0 && a.px[(Math.floor(r / 2) * size + Math.floor(cx)) * 4 + 3] === 255);
  ok(f + ":點外 1 pt 是透明縫(logo 被挖開)" + (k === 1 ? "(1x 縫只有一格,只驗 2x 的中段)" : ""), k === 1 || gapOk);
  ok(f + ":點與縫以外跟一般那張逐像素相同", restSame);
});
{ const ico = fs.readFileSync(path.join(dir, "tray-alert.ico")), base = fs.readFileSync(path.join(dir, "tray.ico")), n = ico.readUInt16LE(4), sizes = [], bad = [];
  const entry = (buf, k) => { const e = 6 + k * 16, off = buf.readUInt32LE(e + 12), sz = buf.readUInt32LE(e + 8); return readPng(buf.subarray(off, off + sz)); };
  for (let k = 0; k < n; k++) {
    const a = entry(ico, k), b = entry(base, k), s = a.w, d = { 16: 6, 24: 9, 32: 12 }[s], g = { 16: 1, 24: 1.5, 32: 2 }[s], r = d / 2, cx = s - r, cy = r; sizes.push(s);
    const c = ((Math.floor(cy)) * s + Math.floor(cx)) * 4;
    if (!(a.px[c] === 0xd9 && a.px[c + 1] === 0x4f && a.px[c + 2] === 0x5c && a.px[c + 3] === 255)) bad.push(s + " 點中心不是 #d94f5c");
    for (let y = 0; y < s; y++) for (let x = 0; x < s; x++) { const i = (y * s + x) * 4, dd = Math.sqrt(circ(x, y, cx, cy, r)); if (dd > r + g + 1 && (a.px[i + 3] !== b.px[i + 3] || a.px[i] !== b.px[i])) { bad.push(s + " 點外不同 " + x + "," + y); y = s; break; } }
  }
  ok("tray-alert.ico:16／24／32 三個尺寸、點中心 #d94f5c、點與縫以外跟 tray.ico 相同" + (bad.length ? ":" + bad.join(";") : ""), JSON.stringify(sizes) === "[16,24,32]" && !bad.length); }
console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
