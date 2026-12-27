"use strict";
// What each game looks like and which input it takes. No rules here: those are in the PLC.
// Coordinates are a 400 x 240 screen, the same the PLC programs use.
const text = (value, x, y, size = 10, colour = "#e8ecf2") => {
  g.fillStyle = colour; g.font = `${size > 12 ? "bold " : ""}${size}px Segoe UI, sans-serif`; g.fillText(value, x, y);
};
const box = (x, y, w, h, colour) => { g.fillStyle = colour; g.fillRect(x, y, w, h); };
const disc = (x, y, r, colour) => { g.fillStyle = colour; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); };
const banner = message => { if (message) text(message, 200, 96, 18); };

const GAMES = {
  rally: {
    title: "Bolt Rally", file: "Rally.scl",
    help: "You are the blue bar on the left and the PLC plays the purple arm. Move with the mouse or ↑ ↓ / W S. First to 5 clears the stage. Four returns fill the boost (click or Space); catch the bolt for 50.",
    keys: { Space: "boost" },
    targetY: 120,
    input(held) {
      if (held.has("up")) this.targetY = Math.max(24, this.targetY - 9), this.moved = true;
      if (held.has("down")) this.targetY = Math.min(216, this.targetY + 9), this.moved = true;
      const out = this.moved ? { targetY: Math.round(this.targetY) } : {};
      this.moved = false;
      return out;
    },
    pointer(x, y, down) { this.targetY = y; this.moved = true; if (down) pressed.boost = true; },
    draw(s) {
      for (let y = 4; y < 240; y += 16) box(199, y, 2, 8, "#2b3444");
      for (let i = 0; i < 4; i++) if (s.bumperW[i] > 0) {
        const [x, y, w, h] = [s.bumperX[i], s.bumperY[i], s.bumperW[i], s.bumperH[i]];
        box(x, y, w, h, "#8792a8"); box(x + 2, y + 2, 2, 2, "#1d232d"); box(x + w - 4, y + h - 4, 2, 2, "#1d232d");
      }
      g.fillStyle = "#ffd166"; g.beginPath();  // the bonus bolt, a hexagon nut
      for (let i = 0; i < 6; i++) g.lineTo(s.boltX + 7 * Math.cos(i * Math.PI / 3), s.boltY + 7 * Math.sin(i * Math.PI / 3));
      g.fill(); disc(s.boltX, s.boltY, 2.5, "#1d232d");
      box(14, s.youY - 22, 6, 44, s.boosting ? "#ff7b54" : "#4dd0e1");
      box(394, 0, 3, 240, "#3a4456"); box(380, s.armY - 22, 6, 44, "#c792ea"); box(386, s.armY - 3, 12, 6, "#c792ea");
      g.fillStyle = "#fff3b0"; g.beginPath();  // the spark
      for (let i = 0; i < 8; i++) { const r = i % 2 ? 2 : 6; g.lineTo(s.ballX + r * Math.cos(i * Math.PI / 4), s.ballY + r * Math.sin(i * Math.PI / 4)); }
      g.fill();
      text(s.youScore, 170, 24, 22); text(s.armScore, 230, 24, 22);
      text("YOU", 170, 36, 10, "#4dd0e1"); text("PLC", 230, 36, 10, "#c792ea");
      text(`stage ${s.stage}   ·   ${s.points} points   ·   rally ${s.rally}`, 200, 235);
      box(24, 8, 60, 6, "#3a4456"); box(24, 8, 0.6 * s.charge, 6, s.charge >= 100 ? "#ff7b54" : "#4dd0e1");
      banner(["Press Start", "", "", "Stage cleared — press Start", "The PLC wins — press Start", "Machine hall champion!"][s.phase]);
    },
  },

  shift: {
    title: "Night Shift", file: "NightShift.scl",
    help: "Bring every fuse to the breaker door before the shift ends. ← → / A D walk, ↑ / W / Space jump (hold for higher), Shift / J dash. A dash switches a drone off; stay out of the steam and the pits.",
    keys: {},
    sent: "",
    input(held) {
      const now = { moveLeft: held.has("left"), moveRight: held.has("right"), jump: held.has("up") || held.has("jump"), dash: held.has("dash") };
      const code = JSON.stringify(now);
      if (code === this.sent) return {};  // only changes: an idle page must not take the robot over
      this.sent = code;
      return now;
    },
    pointer() {},
    ticks: 0, lastX: 0,
    draw(s) {
      const c = s.cameraX, frame = Math.floor(performance.now() / 120) % 2;
      scenery(c);
      for (let i = 0; i < 16; i++) if (s.platW[i] > 0) {  // floors are thick, catwalks are one row of bricks
        const [x, y, w, h] = [s.platX[i] - c, s.platY[i], s.platW[i], s.platH[i]];
        if (h <= 8) { tiles(SPRITES.brick, x, y, w, h); continue; }
        tiles(SPRITES.ground, x, y, w, Math.min(h, 16));  // grass only on top
        if (h > 16) tiles(SPRITES.brick, x, y + 16, w, h - 16);
      }
      const open = s.fusesLeft === 0, door = s.doorX - c;  // the breaker house
      box(door - 20, 170, 40, 46, "#c9ced8"); tiles(SPRITES.brick, door - 22, 162, 44, 8);
      box(door - 11, 184, 22, 32, open ? "#1a1c2c" : "#7a3b2a"); box(door - 3, 175, 6, 6, open ? "#3fbf4f" : "#ff5a5a");
      text(open ? "OPEN" : "LOCKED", door, 158, 8, "#1a1c2c");
      const bob = Math.round(Math.sin(performance.now() / 250) * 2);
      for (let i = 0; i < 5; i++) if (s.fuseX[i] > 0) g.drawImage(SPRITES.fuse, s.fuseX[i] - c - 4, s.fuseY[i] - 7 + bob);
      for (let i = 0; i < 3; i++) if (s.ventX[i] > 0) {
        const x = s.ventX[i] - c;
        box(x - 10, 211, 20, 5, "#5a6478"); for (let j = -7; j < 8; j += 5) box(x + j, 212, 2, 3, "#1a1c2c");
        if (s.ventOn[i]) for (let j = 0; j < 6; j++) disc(x + ((j + frame) % 2 ? 3 : -3), 205 - j * 9, 6, "rgba(255,255,255,0.8)");
      }
      for (let i = 0; i < 4; i++) if (s.droneX[i] > 0) g.drawImage(SPRITES.drone[frame], s.droneX[i] - c - 8, s.droneY[i] - 4);
      const x = Math.round(s.botX) - c, y = Math.round(s.botY), left = s.facing < 0;
      if (s.botX !== this.lastX) this.ticks++;
      const still = Math.abs(s.botX - this.lastX) < 0.1, air = !s.platW.some((w, i) => w > 0 && Math.abs(s.botY + 16 - s.platY[i]) < 0.5
        && s.botX + 12 > s.platX[i] && s.botX < s.platX[i] + w);
      this.lastX = s.botX;
      if (s.dashing) { g.globalAlpha = 0.4; mirrored(SPRITES.walk, x - 14 * s.facing, y, left); g.globalAlpha = 1; }
      mirrored(air ? SPRITES.jump : still || this.ticks % 8 < 4 ? SPRITES.stand : SPRITES.walk, x, y, left);
      box(0, 0, 400, 20, "rgba(26,28,44,0.75)");
      text(`stage ${s.stage}   ·   lives ${s.lives}   ·   fuses left ${s.fusesLeft}   ·   ${s.secondsLeft} s   ·   ${s.points} points`, 200, 14);
      const message = ["Press Start", "", "", "Power is back — press Start", "Shift over — press Start", "All halls lit!"][s.phase];
      if (message) { box(60, 76, 280, 30, "rgba(26,28,44,0.85)"); banner(message); }
    },
  },

  reversi: {
    title: "Reversi", file: "Reversi.scl",
    help: "You have the dark discs and begin. Click a marked square; discs you enclose turn over. The PLC answers. Most discs at the end wins.",
    keys: {},
    cell: null,
    input() {
      const out = this.cell === null ? {} : { cell: this.cell };
      this.cell = null;
      return out;
    },
    pointer(x, y, down) {
      const col = Math.floor((x - 88) / 28), row = Math.floor((y - 8) / 28);
      if (down && col >= 0 && col < 8 && row >= 0 && row < 8) this.cell = row * 8 + col;
    },
    draw(s) {
      box(86, 6, 228, 228, "#3a4456");
      for (let i = 0; i < 64; i++) {
        const x = 88 + (i % 8) * 28, y = 8 + Math.floor(i / 8) * 28;
        box(x + 0.5, y + 0.5, 27, 27, i === s.lastMove ? "#35795a" : "#2a6248");
        if (s.board[i]) disc(x + 14, y + 14, 11, s.board[i] === 1 ? "#151a22" : "#e8ecf2");
        else if (s.phase === 1 && s.legal[i]) disc(x + 14, y + 14, 3, "#ffd166");
      }
      text("YOU (dark)", 43, 30, 10, "#4dd0e1"); text(s.yours, 43, 56, 22);
      text("PLC (light)", 357, 30, 10, "#c792ea"); text(s.plcs, 357, 56, 22);
      if (s.phase === 1) text("your move", 43, 76);
      if (s.phase === 2) text("thinking…", 357, 76);
      const result = s.yours > s.plcs ? "You win!" : s.yours < s.plcs ? "The PLC wins" : "A draw";
      if (s.phase === 0) banner("Press Start");
      if (s.phase === 5) { box(60, 76, 280, 30, "rgba(20,24,31,0.9)"); banner(`${result} — press Start`); }
    },
  },
};
