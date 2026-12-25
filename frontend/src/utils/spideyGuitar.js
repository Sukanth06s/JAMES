// Smooth ambient rooftop acoustic guitar synthesizer using Web Audio API.
// Zero external audio assets — gentle fingerpicked Am7 -> Fmaj7 -> Cmaj7 -> G6 loop
// with warm plucked body filtering, subtle reverb, graceful autoplay recovery, and click-to-strum.

const NOTE_HZ = {
    A2: 110.0,
    B2: 123.47,
    C3: 130.81,
    D3: 146.83,
    E3: 164.81,
    F3: 174.61,
    G3: 196.0,
    A3: 220.0,
    B3: 246.94,
    C4: 261.63,
    D4: 293.66,
    E4: 329.63,
    F4: 349.23,
    G4: 392.0,
    A4: 440.0,
    B4: 493.88,
    C5: 523.25,
    D5: 587.33,
    E5: 659.25,
};

// Two gentle 4-bar fingerpicking phrases (~72 BPM, eighth-note spacing ~0.415s)
const BAR_STEP_SEC = 0.41;

const CHORD_BARS = [
    // Phrase A: warm & spacious
    [
        { notes: ["A2", "E3", "G3", "C4", "E4", "C4", "G3", "B3"], strum: ["A2", "E3", "G3", "C4", "E4"] }, // Am7
        { notes: ["F3", "C4", "E4", "A4", "E4", "C4", "E4", "A3"], strum: ["F3", "C4", "E4", "A4"] },       // Fmaj7
        { notes: ["C3", "G3", "B3", "E4", "B3", "G3", "B3", "D4"], strum: ["C3", "G3", "B3", "E4"] },       // Cmaj7
        { notes: ["G3", "D4", "E4", "B3", "A3", "B3", "D4", "G3"], strum: ["G3", "B3", "D4", "E4"] },       // G6
    ],
    // Phrase B: subtle soaring rooftop melody on top strings
    [
        { notes: ["A2", "E3", "C4", "G4", "E4", "C4", "D4", "B3"], strum: ["A2", "E3", "C4", "E4", "G4"] }, // Am7
        { notes: ["F3", "C4", "A4", "E4", "C4", "G4", "E4", "C4"], strum: ["F3", "C4", "E4", "A4"] },       // Fmaj7
        { notes: ["C3", "G3", "E4", "C5", "B4", "G4", "E4", "G3"], strum: ["C3", "G3", "B3", "E4", "G4"] }, // Cmaj7
        { notes: ["G3", "B3", "D4", "E4", "D4", "B3", "A3", "B3"], strum: ["G3", "B3", "D4", "E4"] },       // G6
    ],
];

function createSoftReverbImpulse(ctx, durationSec = 1.9, decay = 2.6) {
    const length = Math.floor(ctx.sampleRate * durationSec);
    const impulse = ctx.createBuffer(2, length, ctx.sampleRate);
    for (let ch = 0; ch < 2; ch += 1) {
        const data = impulse.getChannelData(ch);
        let lp = 0;
        for (let i = 0; i < length; i += 1) {
            const t = i / length;
            const env = Math.pow(1 - t, decay);
            const white = Math.random() * 2 - 1;
            // One-pole lowpass so the tail feels woody & cozy, never metallic
            lp = lp * 0.72 + white * 0.28;
            data[i] = lp * env * 0.55;
        }
    }
    return impulse;
}

class SpideyGuitarEngine {
    constructor() {
        this.ctx = null;
        this.master = null;
        this.dryGain = null;
        this.wetGain = null;
        this.noiseBuffer = null;
        this.timerId = null;
        this.stepIdx = 0;
        this.barIdx = 0;
        this.phraseIdx = 0;
        this.nextNoteTime = 0;
        this.running = false;
        this.volume = 0.45;
        this.unlockAttached = false;
        this.state = "stopped"; // "playing" | "blocked" | "stopped"
        this.listeners = new Set();
        this.boundUnlock = () => {
            if (!this.running) return;
            this.resumeIfNeeded();
        };
    }

    onStateChange(cb) {
        this.listeners.add(cb);
        cb(this.state);
        return () => this.listeners.delete(cb);
    }

    setState(next) {
        if (this.state === next) return;
        this.state = next;
        for (const cb of this.listeners) {
            try {
                cb(next);
            } catch {
                // ignore listener error
            }
        }
    }

    ensureGraph() {
        if (this.ctx) return this.ctx;
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return null;

        const ctx = new AudioCtx();
        const master = ctx.createGain();
        master.gain.value = 0.0001;

        const dry = ctx.createGain();
        dry.gain.value = 0.85;

        const wet = ctx.createGain();
        wet.gain.value = 0.34;

        const convolver = ctx.createConvolver();
        convolver.buffer = createSoftReverbImpulse(ctx);

        const masterFilter = ctx.createBiquadFilter();
        masterFilter.type = "lowpass";
        masterFilter.frequency.value = 3400;
        masterFilter.Q.value = 0.5;

        dry.connect(masterFilter);
        convolver.connect(wet);
        wet.connect(masterFilter);
        masterFilter.connect(master);
        master.connect(ctx.destination);

        // Short soft finger-pluck noise burst buffer
        const noiseLen = Math.floor(ctx.sampleRate * 0.04);
        const noiseBuf = ctx.createBuffer(1, noiseLen, ctx.sampleRate);
        const nd = noiseBuf.getChannelData(0);
        for (let i = 0; i < noiseLen; i += 1) {
            nd[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / noiseLen, 2.2);
        }

        this.ctx = ctx;
        this.master = master;
        this.dryGain = dry;
        this.wetGain = convolver;
        this.noiseBuffer = noiseBuf;
        return ctx;
    }

    pluckString(freq, when, duration = 2.1, velocity = 0.24) {
        const ctx = this.ctx;
        if (!ctx || !this.dryGain || !this.wetGain || !freq) return;

        // Fundamental (warm triangle) + gentle upper harmonic (sine) for acoustic body
        const osc1 = ctx.createOscillator();
        const osc2 = ctx.createOscillator();
        osc1.type = "triangle";
        osc2.type = "sine";
        osc1.frequency.setValueAtTime(freq, when);
        osc2.frequency.setValueAtTime(freq * 2, when);

        // Subtle pitch settle on attack (feels like real finger-plucked nylon string)
        osc1.detune.setValueAtTime(3.2, when);
        osc1.detune.exponentialRampToValueAtTime(0.2, when + 0.09);

        const osc2Gain = ctx.createGain();
        osc2Gain.gain.setValueAtTime(0.18, when);
        osc2Gain.gain.exponentialRampToValueAtTime(0.02, when + duration * 0.48);

        // Plucked lowpass filter sweep: bright attack -> warm woody decay
        const filter = ctx.createBiquadFilter();
        filter.type = "lowpass";
        filter.Q.value = 1.2;
        const brightPeak = Math.min(3200, freq * 6.5 + 900);
        filter.frequency.setValueAtTime(brightPeak, when);
        filter.frequency.exponentialRampToValueAtTime(Math.max(460, freq * 2.1), when + 0.34);

        // Natural exponential amplitude decay
        const env = ctx.createGain();
        env.gain.setValueAtTime(0.0001, when);
        env.gain.linearRampToValueAtTime(velocity, when + 0.011);
        env.gain.exponentialRampToValueAtTime(velocity * 0.38, when + 0.28);
        env.gain.exponentialRampToValueAtTime(0.0001, when + duration);

        osc1.connect(filter);
        osc2.connect(osc2Gain);
        osc2Gain.connect(filter);
        filter.connect(env);
        env.connect(this.dryGain);
        env.connect(this.wetGain);

        // Soft finger-nail / flesh transient
        if (this.noiseBuffer) {
            const noise = ctx.createBufferSource();
            noise.buffer = this.noiseBuffer;
            const nFilter = ctx.createBiquadFilter();
            nFilter.type = "bandpass";
            nFilter.frequency.value = Math.min(2600, freq * 3 + 700);
            nFilter.Q.value = 1.6;
            const nGain = ctx.createGain();
            nGain.gain.setValueAtTime(velocity * 0.14, when);
            nGain.gain.exponentialRampToValueAtTime(0.0001, when + 0.032);
            noise.connect(nFilter);
            nFilter.connect(nGain);
            nGain.connect(env);
            noise.start(when);
            noise.stop(when + 0.045);
        }

        osc1.start(when);
        osc2.start(when);
        osc1.stop(when + duration + 0.04);
        osc2.stop(when + duration + 0.04);
    }

    setVolume(nextVol) {
        const clamped = Math.max(0, Math.min(1, Number(nextVol)));
        if (Number.isNaN(clamped)) return;
        this.volume = clamped;
        if (this.ctx && this.master && this.running && this.ctx.state === "running") {
            const now = this.ctx.currentTime;
            this.master.gain.cancelScheduledValues(now);
            this.master.gain.setTargetAtTime(Math.max(0.0001, clamped * 0.85), now, 0.045);
        }
    }

    getVolume() {
        return this.volume;
    }

    attachUnlockListeners() {
        if (this.unlockAttached || typeof window === "undefined") return;
        this.unlockAttached = true;
        window.addEventListener("pointerdown", this.boundUnlock, { passive: true });
        window.addEventListener("keydown", this.boundUnlock, { passive: true });
    }

    detachUnlockListeners() {
        if (!this.unlockAttached || typeof window === "undefined") return;
        this.unlockAttached = false;
        window.removeEventListener("pointerdown", this.boundUnlock);
        window.removeEventListener("keydown", this.boundUnlock);
    }

    schedule() {
        if (!this.running || !this.ctx || this.ctx.state !== "running") return;
        const lookAhead = 0.28;
        while (this.nextNoteTime < this.ctx.currentTime + lookAhead) {
            const phrase = CHORD_BARS[this.phraseIdx];
            const bar = phrase[this.barIdx];
            const noteName = bar.notes[this.stepIdx];
            const freq = NOTE_HZ[noteName];

            // Gentle dynamic phrasing: bass note on beat 1 slightly fuller, soft human swing
            const isBass = this.stepIdx === 0;
            const isAccent = this.stepIdx === 3;
            const vel = isBass ? 0.26 : isAccent ? 0.19 : 0.13 + (this.stepIdx % 2 === 0 ? 0.02 : 0);
            const dur = isBass ? 3.2 : 2.1;
            const humanize = (this.stepIdx % 2 === 1 ? 0.014 : 0) + (Math.random() - 0.5) * 0.008;

            this.pluckString(freq, Math.max(this.ctx.currentTime, this.nextNoteTime + humanize), dur, vel);

            this.nextNoteTime += BAR_STEP_SEC;
            this.stepIdx += 1;
            if (this.stepIdx >= bar.notes.length) {
                this.stepIdx = 0;
                this.barIdx += 1;
                if (this.barIdx >= phrase.length) {
                    this.barIdx = 0;
                    this.phraseIdx = (this.phraseIdx + 1) % CHORD_BARS.length;
                }
            }
        }
    }

    async resumeIfNeeded() {
        const ctx = this.ensureGraph();
        if (!ctx || !this.running) return;
        try {
            if (ctx.state === "suspended") {
                await ctx.resume();
            }
        } catch {
            this.setState("blocked");
            this.attachUnlockListeners();
            return;
        }

        if (ctx.state === "running" && this.running) {
            this.detachUnlockListeners();
            const now = ctx.currentTime;
            this.master.gain.cancelScheduledValues(now);
            this.master.gain.setValueAtTime(Math.max(0.0001, this.master.gain.value), now);
            this.master.gain.linearRampToValueAtTime(Math.max(0.0001, this.volume * 0.85), now + 0.35);
            if (this.nextNoteTime < now) {
                this.nextNoteTime = now + 0.06;
            }
            if (!this.timerId) {
                this.timerId = window.setInterval(() => this.schedule(), 85);
            }
            this.schedule();
            this.setState("playing");
        } else if (this.running) {
            this.setState("blocked");
            this.attachUnlockListeners();
        }
    }

    start() {
        if (this.running) {
            if (this.ctx && this.ctx.state !== "running") {
                this.resumeIfNeeded();
            }
            return;
        }
        this.running = true;
        this.resumeIfNeeded();
    }

    stop() {
        this.running = false;
        this.detachUnlockListeners();
        if (this.timerId) {
            window.clearInterval(this.timerId);
            this.timerId = null;
        }
        if (this.ctx && this.master) {
            const now = this.ctx.currentTime;
            this.master.gain.cancelScheduledValues(now);
            this.master.gain.setValueAtTime(Math.max(0.0001, this.master.gain.value), now);
            this.master.gain.exponentialRampToValueAtTime(0.0001, now + 0.14);
        }
        this.setState("stopped");
    }

    playStrumChord() {
        const ctx = this.ensureGraph();
        if (!ctx) return;
        const trigger = () => {
            if (!this.running && this.master) {
                const now = ctx.currentTime;
                this.master.gain.cancelScheduledValues(now);
                this.master.gain.setValueAtTime(Math.max(0.0001, this.volume * 0.8), now);
            }
            const phrase = CHORD_BARS[this.phraseIdx];
            const bar = phrase[this.barIdx];
            const now = ctx.currentTime + 0.01;
            bar.strum.forEach((n, i) => {
                this.pluckString(NOTE_HZ[n], now + i * 0.042, 2.4, 0.22 - i * 0.015);
            });
        };
        if (ctx.state === "suspended") {
            ctx.resume().then(trigger).catch(() => {});
        } else {
            trigger();
        }
    }
}

export const spideyGuitar = new SpideyGuitarEngine();
