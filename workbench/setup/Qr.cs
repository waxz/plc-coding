using System;
using System.Collections.Generic;
using System.Drawing;
using System.Text;

namespace PlcProof.Setup
{
    /// <summary>A QR code (ISO/IEC 18004) of a short text: byte mode, error correction M, versions 1 to 10.
    /// Made here, because the key in it must not go to a web service.</summary>
    public static class Qr
    {
        static readonly int[] EccPerBlock = { 0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26 };
        static readonly int[] Blocks = { 0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5 };
        static readonly int[][] Align = { null, new int[0], new[] { 6, 18 }, new[] { 6, 22 }, new[] { 6, 26 }, new[] { 6, 30 }, new[] { 6, 34 },
            new[] { 6, 22, 38 }, new[] { 6, 24, 42 }, new[] { 6, 26, 46 }, new[] { 6, 28, 50 } };

        /// <summary>[row, column]: true is dark. Without the white border, which a reader needs.</summary>
        public static bool[,] Encode(string text)
        {
            byte[] bytes = Encoding.UTF8.GetBytes(text);
            int version = 1;
            while (version <= 10 && 4 + (version < 10 ? 8 : 16) + bytes.Length * 8 > DataCodewords(version) * 8) version++;
            if (version > 10) throw new ArgumentException("too long for this QR code");

            var bits = new List<bool>();
            Append(bits, 4, 4);
            Append(bits, bytes.Length, version < 10 ? 8 : 16);
            foreach (byte b in bytes) Append(bits, b, 8);
            int room = DataCodewords(version) * 8;
            Append(bits, 0, Math.Min(4, room - bits.Count));
            Append(bits, 0, (8 - bits.Count % 8) % 8);
            for (int pad = 0xEC; bits.Count < room; pad ^= 0xEC ^ 0x11) Append(bits, pad, 8);
            var data = new byte[bits.Count / 8];
            for (int i = 0; i < bits.Count; i++) if (bits[i]) data[i / 8] |= (byte)(0x80 >> (i % 8));

            int size = version * 4 + 17;
            var modules = new bool[size, size];
            var taken = new bool[size, size];  // finder, timing, alignment, format and version areas
            DrawPatterns(modules, taken, version, size);
            DrawData(modules, taken, WithEcc(data, version), size);

            bool[,] best = null;
            int least = int.MaxValue;
            for (int mask = 0; mask < 8; mask++)
            {
                var tried = (bool[,])modules.Clone();
                for (int r = 0; r < size; r++) for (int c = 0; c < size; c++) if (!taken[r, c] && Masked(mask, r, c)) tried[r, c] = !tried[r, c];
                DrawFormat(tried, null, mask, size);
                int score = Penalty(tried, size);
                if (score < least) { least = score; best = tried; }
            }
            return best;
        }

        public static Bitmap Picture(string text, int side)
        {
            bool[,] code = Encode(text);
            int modules = code.GetLength(0) + 8, scale = Math.Max(1, side / modules), edge = modules * scale;
            var picture = new Bitmap(edge, edge);
            using (var g = Graphics.FromImage(picture))
            {
                g.Clear(Color.White);
                for (int r = 0; r < modules - 8; r++) for (int c = 0; c < modules - 8; c++)
                    if (code[r, c]) g.FillRectangle(Brushes.Black, (c + 4) * scale, (r + 4) * scale, scale, scale);
            }
            return picture;
        }

        static void Append(List<bool> bits, int value, int count)
        {
            for (int i = count - 1; i >= 0; i--) bits.Add((value >> i & 1) != 0);
        }

        static int RawCodewords(int version)
        {
            int size = version * 4 + 17, modules = size * size - 3 * 64 - 2 * 15 - 1 - 2 * (size - 16);
            int n = Align[version].Length;
            if (n > 0) modules -= (n * n - 3) * 25 - (n - 2) * 2 * 5;
            if (version >= 7) modules -= 36;
            return modules / 8;
        }

        static int DataCodewords(int version) { return RawCodewords(version) - EccPerBlock[version] * Blocks[version]; }

        static byte[] WithEcc(byte[] data, int version)
        {
            int blocks = Blocks[version], ecc = EccPerBlock[version], raw = RawCodewords(version);
            int shorter = blocks - raw % blocks, length = raw / blocks - ecc;  // the first blocks have one byte less
            var parts = new List<byte[]>();
            var checks = new List<byte[]>();
            byte[] divisor = Divisor(ecc);
            for (int b = 0, at = 0; b < blocks; b++)
            {
                var part = new byte[length + (b < shorter ? 0 : 1)];
                Array.Copy(data, at, part, 0, part.Length);
                at += part.Length;
                parts.Add(part);
                checks.Add(Remainder(part, divisor));
            }
            var all = new List<byte>(raw);
            for (int i = 0; i <= length; i++) foreach (byte[] part in parts) if (i < part.Length) all.Add(part[i]);
            for (int i = 0; i < ecc; i++) foreach (byte[] check in checks) all.Add(check[i]);
            return all.ToArray();
        }

        static byte Times(int x, int y)  // in GF(2^8) with 0x11D
        {
            int z = 0;
            for (int i = 7; i >= 0; i--) { z = (z << 1) ^ ((z >> 7) * 0x11D); z ^= (y >> i & 1) * x; }
            return (byte)z;
        }

        static byte[] Divisor(int degree)
        {
            var made = new byte[degree];
            made[degree - 1] = 1;
            for (int i = 0, root = 1; i < degree; i++, root = Times(root, 2))
                for (int j = 0; j < degree; j++) made[j] = (byte)(Times(made[j], root) ^ (j + 1 < degree ? made[j + 1] : 0));
            return made;
        }

        static byte[] Remainder(byte[] data, byte[] divisor)
        {
            var rest = new byte[divisor.Length];
            foreach (byte b in data)
            {
                int factor = b ^ rest[0];
                Array.Copy(rest, 1, rest, 0, rest.Length - 1);
                rest[rest.Length - 1] = 0;
                for (int i = 0; i < rest.Length; i++) rest[i] ^= Times(divisor[i], factor);
            }
            return rest;
        }

        static void Put(bool[,] m, bool[,] taken, int r, int c, bool dark) { m[r, c] = dark; if (taken != null) taken[r, c] = true; }

        static void DrawPatterns(bool[,] m, bool[,] taken, int version, int size)
        {
            for (int i = 0; i < size; i++) { Put(m, taken, 6, i, i % 2 == 0); Put(m, taken, i, 6, i % 2 == 0); }
            foreach (int[] at in new[] { new[] { 3, 3 }, new[] { 3, size - 4 }, new[] { size - 4, 3 } })
                for (int dr = -4; dr <= 4; dr++) for (int dc = -4; dc <= 4; dc++)
                {
                    int r = at[0] + dr, c = at[1] + dc, ring = Math.Max(Math.Abs(dr), Math.Abs(dc));
                    if (r >= 0 && r < size && c >= 0 && c < size) Put(m, taken, r, c, ring != 2 && ring != 4);
                }
            int[] places = Align[version];
            for (int i = 0; i < places.Length; i++) for (int j = 0; j < places.Length; j++)
            {
                if (i == 0 && j == 0 || i == 0 && j == places.Length - 1 || i == places.Length - 1 && j == 0) continue;  // finders
                for (int dr = -2; dr <= 2; dr++) for (int dc = -2; dc <= 2; dc++)
                    Put(m, taken, places[i] + dr, places[j] + dc, Math.Max(Math.Abs(dr), Math.Abs(dc)) != 1);
            }
            DrawFormat(m, taken, 0, size);
            if (version < 7) return;
            int rest = version;
            for (int i = 0; i < 12; i++) rest = (rest << 1) ^ ((rest >> 11) * 0x1F25);
            int bits = version << 12 | rest;
            for (int i = 0; i < 18; i++)
            {
                bool dark = (bits >> i & 1) != 0;
                Put(m, taken, i / 3, size - 11 + i % 3, dark);
                Put(m, taken, size - 11 + i % 3, i / 3, dark);
            }
        }

        static void DrawFormat(bool[,] m, bool[,] taken, int mask, int size)
        {
            int rest = mask;  // error correction M is 00
            for (int i = 0; i < 10; i++) rest = (rest << 1) ^ ((rest >> 9) * 0x537);
            int bits = (mask << 10 | rest) ^ 0x5412;
            Func<int, bool> bit = i => (bits >> i & 1) != 0;
            for (int i = 0; i <= 5; i++) Put(m, taken, i, 8, bit(i));
            Put(m, taken, 7, 8, bit(6)); Put(m, taken, 8, 8, bit(7)); Put(m, taken, 8, 7, bit(8));
            for (int i = 9; i < 15; i++) Put(m, taken, 8, 14 - i, bit(i));
            for (int i = 0; i < 8; i++) Put(m, taken, 8, size - 1 - i, bit(i));
            for (int i = 8; i < 15; i++) Put(m, taken, size - 15 + i, 8, bit(i));
            Put(m, taken, size - 8, 8, true);
        }

        static void DrawData(bool[,] m, bool[,] taken, byte[] data, int size)
        {
            int i = 0;
            for (int right = size - 1; right >= 1; right -= 2)
            {
                if (right == 6) right = 5;
                for (int v = 0; v < size; v++) for (int j = 0; j < 2; j++)
                {
                    int c = right - j, r = (right + 1 & 2) == 0 ? size - 1 - v : v;
                    if (taken[r, c] || i >= data.Length * 8) continue;
                    m[r, c] = (data[i / 8] >> (7 - i % 8) & 1) != 0;
                    i++;
                }
            }
        }

        static bool Masked(int mask, int r, int c)
        {
            switch (mask)
            {
                case 0: return (r + c) % 2 == 0;
                case 1: return r % 2 == 0;
                case 2: return c % 3 == 0;
                case 3: return (r + c) % 3 == 0;
                case 4: return (c / 3 + r / 2) % 2 == 0;
                case 5: return r * c % 2 + r * c % 3 == 0;
                case 6: return (r * c % 2 + r * c % 3) % 2 == 0;
                default: return ((r + c) % 2 + r * c % 3) % 2 == 0;
            }
        }

        // how hard the pattern is to read: runs, blocks, shapes like a finder, uneven darkness
        static int Penalty(bool[,] m, int size)
        {
            int score = 0, dark = 0;
            for (int turn = 0; turn < 2; turn++)
                for (int a = 0; a < size; a++)
                {
                    var line = new StringBuilder();
                    for (int b = 0; b < size; b++) line.Append((turn == 0 ? m[a, b] : m[b, a]) ? '1' : '0');
                    string text = line.ToString();
                    for (int b = 0, run = 1; b < size; b++, run++)
                        if (b + 1 == size || text[b + 1] != text[b]) { if (run >= 5) score += run - 2; run = 0; }
                    foreach (string shape in new[] { "10111010000", "00001011101" })
                        for (int at = text.IndexOf(shape, StringComparison.Ordinal); at >= 0; at = text.IndexOf(shape, at + 1, StringComparison.Ordinal)) score += 40;
                }
            for (int r = 0; r < size; r++) for (int c = 0; c < size; c++)
            {
                if (m[r, c]) dark++;
                if (r + 1 < size && c + 1 < size && m[r, c] == m[r + 1, c] && m[r, c] == m[r, c + 1] && m[r, c] == m[r + 1, c + 1]) score += 3;
            }
            return score + Math.Abs(dark * 20 - size * size * 10) / (size * size) * 10;
        }
    }
}
