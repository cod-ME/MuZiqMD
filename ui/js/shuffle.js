// True shuffle: an unbiased Fisher–Yates permutation driven by the system's
// cryptographic RNG. Every song plays exactly once before anything repeats;
// there is no weighting by plays, ratings or "similar" tracks.

export function randInt(n) {
  // Rejection sampling removes modulo bias.
  const limit = Math.floor(0x100000000 / n) * n;
  const a = new Uint32Array(1);
  do { crypto.getRandomValues(a); } while (a[0] >= limit);
  return a[0] % n;
}

export function trueShuffle(items) {
  const a = items.slice();
  for (let i = a.length - 1; i > 0; i--) {
    const j = randInt(i + 1);
    const t = a[i]; a[i] = a[j]; a[j] = t;
  }
  return a;
}

// Reshuffle for the next lap of "repeat all": a fresh permutation, but never
// starting with the song that just finished.
export function nextLap(items, lastPlayed) {
  const a = trueShuffle(items);
  if (a.length > 1 && a[0] === lastPlayed) {
    const j = 1 + randInt(a.length - 1);
    const t = a[0]; a[0] = a[j]; a[j] = t;
  }
  return a;
}
