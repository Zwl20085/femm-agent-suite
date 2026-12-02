// Harmonic spectrum of a periodic waveform (pure).
//
// Assumptions, stated so the page can show them:
// - the samples are uniform in x (checked; non-uniform sampling is refused, never resampled);
// - the samples cover a whole number m of periods P of the waveform: either the end point is excluded
//   (x_last - x_0 + dx = m P) or it repeats the start (x_last - x_0 = m P, then the last sample is dropped);
//   anything else is refused, because a window that is not a whole period leaks between bins;
// - the window's bin k is order k / m of the period P. Amplitudes are single-sided peak values (the mean for
//   order 0; the Nyquist bin halved), the same convention as femm_agent's estimate.harmonics;
// - THD = sqrt(sum of amplitude^2 over orders > 1) / amplitude of order 1 (bins between 0 and 1, which a
//   strictly periodic waveform leaves at zero, are reported separately as subharmonic content).

export class SpectrumError extends Error {}

const REL = 1e-6;     // relative tolerance on steps and spans: x columns are written with >= 9 significant digits

/** The uniform step of x, or a SpectrumError naming the first step that differs. */
export function uniformStep(x) {
  const n = x.length;
  if (n < 4) throw new SpectrumError(`need at least 4 samples, got ${n}`);
  const dx = (x[n - 1] - x[0]) / (n - 1);
  if (!(Math.abs(dx) > 0)) throw new SpectrumError("x does not advance");
  for (let i = 1; i < n; i++) {
    const s = x[i] - x[i - 1];
    if (!Number.isFinite(s) || Math.abs(s - dx) > REL * Math.abs(dx) * 10 + 1e-12 * Math.abs(x[i])) {
      throw new SpectrumError(`non-uniform sampling: step ${i} is ${s}, the mean step is ${dx} (refused, not resampled)`);
    }
  }
  return dx;
}

/** {y (the samples of whole periods), periods m, dxStep, droppedEnd} for samples x, y of a waveform of period P. */
export function periodWindow(x, y, period) {
  if (!(period > 0)) throw new SpectrumError("the period must be positive");
  if (x.length !== y.length) throw new SpectrumError("x and y differ in length");
  for (const v of y) if (!Number.isFinite(v)) throw new SpectrumError("the waveform has missing values");
  const dx = uniformStep(x);
  const span = Math.abs(x[x.length - 1] - x[0]);
  const step = Math.abs(dx);
  const whole = (s) => { const m = Math.round(s / period); return m >= 1 && Math.abs(s - m * period) <= REL * period * Math.max(1, m) ? m : 0; };
  let m = whole(span + step);
  if (m) return { y: Array.from(y), periods: m, dx: step, droppedEnd: false };
  m = whole(span);
  if (m) return { y: Array.from(y).slice(0, -1), periods: m, dx: step, droppedEnd: true };
  throw new SpectrumError(`the samples span ${span} (+ one step ${step}), not a whole number of periods of ${period}: ` +
    "a partial period would leak between harmonics, so no spectrum is computed");
}

/** Single-sided amplitude and phase (deg) of one window, by direct DFT (n <= a few thousand). */
export function dft(y) {
  const n = y.length;
  const half = Math.floor(n / 2);
  const amp = new Float64Array(half + 1), phase = new Float64Array(half + 1);
  for (let k = 0; k <= half; k++) {
    let re = 0, im = 0;
    for (let i = 0; i < n; i++) {
      const a = (-2 * Math.PI * k * i) / n;
      re += y[i] * Math.cos(a);
      im += y[i] * Math.sin(a);
    }
    re /= n; im /= n;
    let A = 2 * Math.hypot(re, im);
    if (k === 0) A = Math.abs(re);
    else if (n % 2 === 0 && k === half) A /= 2;
    amp[k] = A;
    phase[k] = (Math.atan2(im, re) * 180) / Math.PI;
  }
  return { amp, phase };
}

/** Spectrum of x, y with period P: {orders [{order, amplitude, phase}], thd, fundamental, subharmonic, periods,
 *  samples, droppedEnd}. */
export function spectrum(x, y, period) {
  const w = periodWindow(x, y, period);
  const { amp, phase } = dft(w.y);
  const orders = [];
  for (let k = 0; k < amp.length; k++) orders.push({ order: k / w.periods, amplitude: amp[k], phase: phase[k] });
  const fund = orders.find((o) => Math.abs(o.order - 1) < 1e-12);
  const a1 = fund ? fund.amplitude : 0;
  let h2 = 0, sub = 0;
  for (const o of orders) {
    if (o.order > 1 + 1e-12) h2 += o.amplitude * o.amplitude;
    else if (o.order > 1e-12 && o.order < 1 - 1e-12) sub += o.amplitude * o.amplitude;
  }
  // the largest component above order 0: THD is reported only when that is the fundamental (for a torque ripple the
  // 6th order dominates and THD against an order 1 near zero means nothing)
  const dominant = orders.slice(1).reduce((b, o) => (o.amplitude > b.amplitude ? o : b), { order: null, amplitude: -1 });
  const thdMeaningful = a1 > 0 && dominant.order !== null && Math.abs(dominant.order - 1) < 1e-12;
  return { orders, fundamental: a1, thd: thdMeaningful ? Math.sqrt(h2) / a1 : null, subharmonic: a1 > 0 ? Math.sqrt(sub) / a1 : null,
    dominant, mean: orders[0].amplitude, periods: w.periods, samples: w.y.length, droppedEnd: w.droppedEnd };
}
