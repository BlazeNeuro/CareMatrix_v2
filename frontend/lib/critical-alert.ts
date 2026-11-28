/**
 * Web Audio API critical emergency chime + visual alert helpers.
 * Gracefully degrades if Web Audio is unavailable or blocked by autoplay policy.
 */

export async function playCriticalAlertSound(): Promise<boolean> {
  if (typeof window === "undefined") {
    return false;
  }

  const AudioCtx =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext })
      .webkitAudioContext;

  if (!AudioCtx) {
    return false;
  }

  try {
    const ctx = new AudioCtx();
    if (ctx.state === "suspended") {
      await ctx.resume();
    }

    const now = ctx.currentTime;
    const tones = [880, 1174.66, 880]; // A5 -> D6 -> A5 urgent hospital chime
    tones.forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, now + idx * 0.16);

      gain.gain.setValueAtTime(0.001, now + idx * 0.16);
      gain.gain.exponentialRampToValueAtTime(0.18, now + idx * 0.16 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.16 + 0.14);

      osc.connect(gain);
      gain.connect(ctx.destination);

      osc.start(now + idx * 0.16);
      osc.stop(now + idx * 0.16 + 0.15);
    });

    window.setTimeout(() => {
      void ctx.close().catch(() => {});
    }, 650);
    return true;
  } catch {
    return false;
  }
}
