// Renders PWA icons from public/icon.svg. Run: npm run icons
import sharp from "sharp";
import { readFileSync } from "node:fs";

const svg = readFileSync(new URL("../public/icon.svg", import.meta.url));
const out = (name) => new URL(`../public/${name}`, import.meta.url).pathname;

for (const size of [192, 512]) {
  await sharp(svg).resize(size, size).png().toFile(out(`icon-${size}.png`));
}
// Maskable: shrink artwork into the 80% safe zone on the same background.
const inner = await sharp(svg).resize(410, 410).png().toBuffer();
await sharp({ create: { width: 512, height: 512, channels: 4, background: "#172038" } })
  .composite([{ input: inner, gravity: "center" }]).png().toFile(out("icon-maskable-512.png"));
await sharp(svg).resize(180, 180).png().toFile(out("apple-touch-icon.png"));
await sharp(svg).resize(64, 64).png().toFile(out("favicon-64.png"));
console.log("icons written");
