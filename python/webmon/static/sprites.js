"use strict";
// Original pixel art in the manner of 16-bit platformers. One letter is one screen unit.
const INK = { k: "#1a1c2c", w: "#f4f4f4", y: "#ffd33d", o: "#e8871e", t: "#2ec4b6", d: "#17867d",
              s: "#9aa5b8", g: "#5a6478", p: "#b86be0", q: "#7a3fa0", r: "#ff5a5a", G: "#3fbf4f", D: "#24803a",
              b: "#c8642c", B: "#8a3c1c", h: "#f0a060" };

function sprite(rows) {
  const image = document.createElement("canvas");
  image.width = rows[0].length; image.height = rows.length;
  const c = image.getContext("2d");
  rows.forEach((row, y) => [...row].forEach((ink, x) => { if (INK[ink]) { c.fillStyle = INK[ink]; c.fillRect(x, y, 1, 1); } }));
  return image;
}

// the service robot, facing right: yellow hard hat, a lens, teal body
const HEAD = ["....yyyy....", "..yyyyyyyy..", ".yyyyyyyyyy.", ".oooooooooo.", "..ssssssss..",
              "..sswwkswwk.", "..sswwkswwk.", "..ssssssss..", "...tttttt...",
              "..ttttyttt..", ".sttttytttt.", ".s.tttttt.s.", "...dddddd..."];
const SPRITES = {
  stand: sprite([...HEAD, "...gg..gg...", "...gg..gg...", "..kkk..kkk.."]),
  walk: sprite([...HEAD, "..gg....gg..", ".gg......gg.", ".kk......kkk"]),
  jump: sprite([...HEAD, "..gggggggg..", ".kk......kk.", "............"]),
  drone: [0, 1].map(frame => sprite([
    frame ? "ssss........ssss" : "..ssss....ssss..",
    ".......ss.......", "....pppppppp....", "..pppppppppppp..", ".ppwwkppppwwkpp.", ".ppwwkppppwwkpp.",
    "..pppppppppppp..", "...qqqqqqqqqq...", ".....q....q.....",
  ])),
  fuse: sprite(["..ssss..", "..ssss..", ".gggggg.", ".ywyyyy.", ".ywyyyy.", ".ywyrry.", ".ywrryy.", ".yrrrry.",
                ".yyrryy.", ".yrryyy.", ".yryyyy.", ".gggggg.", "..ssss..", "..ssss.."]),
  ground: sprite(["GGGGGGGGGGGGGGGG", "GGGGGGGGGGGGGGGG", "DGDGGGDGDGGGDGDG", "DDDDDDDDDDDDDDDD",
                  "bbbbbbbBbbbbbbbB", "bhbbbbbBbhbbbbbB", "bbbbbbbBbbbbbbbB", "BBBBBBBBBBBBBBBB",
                  "bbbBbbbbbbbBbbbb", "hbbBbhbbhbbBbhbb", "bbbBbbbbbbbBbbbb", "BBBBBBBBBBBBBBBB",
                  "bbbbbbbBbbbbbbbB", "bhbbbbbBbhbbbbbB", "bbbbbbbBbbbbbbbB", "BBBBBBBBBBBBBBBB"]),
  brick: sprite(["hhhhhhhBhhhhhhhB", "bbbbbbbBbbbbbbbB", "bbbbbbbBbbbbbbbB", "BBBBBBBBBBBBBBBB",
                 "hhhBhhhhhhhBhhhh", "bbbBbbbbbbbBbbbb", "bbbBbbbbbbbBbbbb", "BBBBBBBBBBBBBBBB"]),
};

// Repeats a tile over a rectangle, cut off at its edges.
function tiles(image, x, y, w, h) {
  for (let ty = 0; ty < h; ty += image.height)
    for (let tx = 0; tx < w; tx += image.width) {
      const cw = Math.min(image.width, w - tx), ch = Math.min(image.height, h - ty);
      g.drawImage(image, 0, 0, cw, ch, x + tx, y + ty, cw, ch);
    }
}

function mirrored(image, x, y, left) {
  g.save();
  g.translate(x + (left ? image.width : 0), y);
  g.scale(left ? -1 : 1, 1);
  g.drawImage(image, 0, 0);
  g.restore();
}

// Sky, then clouds and hills that move slower than the hall itself.
function scenery(camera) {
  g.fillStyle = "#6fb7ff"; g.fillRect(0, 0, 400, 240);
  for (let i = -1; i < 4; i++) {
    const x = i * 170 + 40 - (camera * 0.2 % 170), y = 34 + ((i + 4) % 2) * 22;
    g.fillStyle = "#f4f8ff";
    for (const [dx, dy, w, h] of [[0, 8, 48, 10], [8, 2, 16, 8], [22, -2, 18, 12]]) g.fillRect(x + dx, y + dy, w, h);
  }
  for (const [speed, height, colour, gap] of [[0.35, 66, "#8fd694", 220], [0.6, 42, "#57b868", 150]]) {
    for (let i = -1; i < 5; i++) {
      const x = i * gap - (camera * speed % gap);
      g.fillStyle = colour;
      for (let step = 0; step < height; step += 6) {
        const half = 12 + Math.sqrt(step / height) * 62;
        g.fillRect(x + 70 - half, 216 - height + step, 2 * half, 6);
      }
    }
  }
}
