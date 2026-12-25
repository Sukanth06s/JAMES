// Multi-style ambient rooftop acoustic guitar + stereo wind & chimney ambience engine.
// Features 4 distinct Chill guitar styles (Folk Travis, Bossa Nova, 3/4 Waltz, Swung Blues)
// and 3 distinct upbeat Focus Mode styles (Steady Groove, Open-Tuning 3+3+2, Flow State Pulse),
// using varied timbres, real rests, chord double-stops, palm mutes, and blues bends.

const NOTE_HZ = {
    E2: 82.41, Fs2: 92.5, G2: 98.0, A2: 110.0, Bb2: 116.54, B2: 123.47,
    C3: 130.81, Cs3: 138.59, D3: 146.83, E3: 164.81, F3: 174.61, Fs3: 185.0,
    G3: 196.0, Gs3: 207.65, A3: 220.0, Bb3: 233.08, B3: 246.94,
    C4: 261.63, Cs4: 277.18, D4: 293.66, Ds4: 311.13, E4: 329.63, F4: 349.23,
    Fs4: 369.99, G4: 392.0, Gs4: 415.3, A4: 440.0, Bb4: 466.16, B4: 493.88,
    C5: 523.25, Cs5: 554.37, D5: 587.33, E5: 659.25, Fs5: 739.99, G5: 783.99,
};

// Shorthand step builders
const m = (notes, vel = 0.16) => ({ notes: Array.isArray(notes) ? notes : [notes], mute: true, vel, dur: 0.13 });
const ch = (notes, vel = 0.18, dur = 1.6) => ({ notes, vel, dur });
const b = (note, vel = 0.2, dur = 1.2) => ({ notes: [note], vel, dur, bend: -26 });

const PLAYLISTS = {
    chill: [
        {
            id: "sunset-folk",
            title: "Sunset Folk",
            style: "Travis Pick · Steel",
            timbre: "steel",
            stepSec: 0.26,
            swing: 0.0,
            bars: [
                // G — bright alternating root-5th Travis pick with crisp pinched double-stops
                { strum: ["G2", "B3", "D4", "G4"], steps: [ch(["G2", "B4"], 0.23, 2.2), null, "D3", "G3", "G2", ch(["B3", "D4"], 0.15, 0.9), "D3", null] },
                // Em7
                { strum: ["E2", "B3", "D4", "G4"], steps: [ch(["E2", "G4"], 0.23, 2.2), null, "B2", "E3", "E2", ch(["D4", "Fs4"], 0.15, 0.9), "B2", "D4"] },
                // Cmaj7
                { strum: ["C3", "E3", "B3", "E4"], steps: [ch(["C3", "E4"], 0.22, 2.1), null, "G3", "B3", "C3", ch(["E4", "G4"], 0.15, 1.0), "G3", null] },
                // Dsus4 -> D
                { strum: ["D3", "A3", "D4", "G4"], steps: [ch(["D3", "G4"], 0.22, 1.6), null, "A3", "Fs4", ch(["D3", "A3"], 0.17, 1.2), "D4", "Fs4", "A4"] },
            ],
        },
        {
            id: "midnight-bossa",
            title: "Midnight Bossa",
            style: "Bossa Nova · Nylon",
            timbre: "nylon",
            stepSec: 0.24,
            swing: 0.02,
            // Authentic syncopated Brazilian bossa comping with woody rests!
            bars: [
                { strum: ["A2", "G3", "C4", "E4"], steps: [ch(["A2", "G3", "C4", "E4"], 0.22, 1.1), null, null, ch(["G3", "C4", "E4"], 0.17, 0.6), "E3", null, ch(["G3", "C4", "E4"], 0.16, 0.8), null] },
                { strum: ["D3", "Fs3", "C4", "E4"], steps: [ch(["D3", "Fs3", "C4", "E4"], 0.21, 1.1), null, null, ch(["Fs3", "C4", "E4"], 0.17, 0.6), "A2", null, ch(["Fs3", "B3", "E4"], 0.15, 0.8), null] },
                { strum: ["G2", "Fs3", "B3", "E4"], steps: [ch(["G2", "Fs3", "B3", "D4"], 0.22, 1.2), null, null, ch(["Fs3", "B3", "D4"], 0.16, 0.65), "D3", null, ch(["Fs3", "B3", "E4"], 0.16, 0.85), null] },
                { strum: ["C3", "E3", "B3", "D4"], steps: [ch(["C3", "E3", "B3", "D4"], 0.21, 1.2), null, "G2", ch(["E3", "B3", "D4"], 0.16, 0.65), null, "G3", ch(["E3", "B3", "E4"], 0.14, 0.7), null] },
            ],
        },
        {
            id: "rainy-waltz",
            title: "Rainy Waltz",
            style: "3/4 Waltz · Warm Nylon",
            timbre: "nylon",
            stepSec: 0.34,
            swing: 0.0,
            // True 3/4 waltz feel (6 steps/bar: ONE-and-TWO-and-THREE-and)
            bars: [
                { strum: ["D3", "A3", "D4", "F4"], steps: [ch(["D3", "F4"], 0.24, 2.5), null, ch(["A3", "D4"], 0.14, 0.75), "A4", ch(["A3", "D4"], 0.14, 0.75), "G4"] },
                { strum: ["Bb2", "F3", "Bb3", "D4"], steps: [ch(["Bb2", "F4"], 0.23, 2.5), null, ch(["F3", "Bb3"], 0.14, 0.75), "D4", ch(["F3", "D4"], 0.14, 0.75), "E4"] },
                { strum: ["F3", "C4", "F4", "A4"], steps: [ch(["F3", "C5"], 0.23, 2.5), null, ch(["C4", "F4"], 0.14, 0.75), "A4", ch(["C4", "F4"], 0.14, 0.75), "G4"] },
                { strum: ["C3", "G3", "C4", "E4"], steps: [ch(["C3", "E4"], 0.23, 2.5), null, ch(["G3", "C4"], 0.14, 0.75), "D4", ch(["G3", "E4"], 0.14, 0.75), null] },
            ],
        },
        {
            id: "blues-porch",
            title: "Blues Porch",
            style: "Swung Shuffle · Blues",
            timbre: "blues",
            stepSec: 0.25,
            swing: 0.085,
            // Swung blues bassline, muted string slaps, & bent blues 3rds/7ths!
            bars: [
                { strum: ["E2", "B2", "D3", "Gs3"], steps: [ch(["E2", "B2"], 0.24, 1.3), null, m("E2", 0.14), b("G4", 0.19, 0.9), ch(["E2", "Gs3", "D4"], 0.19, 1.0), m("B2", 0.14), "D4", "B3"] },
                { strum: ["A2", "E3", "G3", "Cs4"], steps: [ch(["A2", "E3"], 0.23, 1.3), null, m("A2", 0.14), b("C5", 0.18, 0.9), ch(["A2", "Cs4", "G4"], 0.18, 1.0), m("E3", 0.14), "G4", "E4"] },
                { strum: ["E2", "B2", "D3", "Gs3"], steps: [ch(["E2", "Gs3"], 0.23, 1.3), null, m("E2", 0.14), "B4", b("A4", 0.18, 0.8), m("B2", 0.13), "G4", "E4"] },
                { strum: ["B2", "Fs3", "A3", "Ds4"], steps: [ch(["B2", "A3", "Ds4"], 0.22, 1.3), null, "Fs3", b("A4", 0.19, 0.8), "B2", m("B2", 0.15), "Ds4", "Fs4"] },
            ],
        },
    ],
    focus: [
        {
            id: "steady-groove",
            title: "Steady Groove",
            style: "Focus · Driving Rhythm",
            timbre: "steel",
            stepSec: 0.205,
            swing: 0.0,
            // Crisp palm-muted pulse + upbeat acoustic accents that keep energy locked in
            bars: [
                { strum: ["B2", "Fs3", "A3", "D4"], steps: [ch(["B2", "D4"], 0.22, 1.1), m("B2", 0.15), "Fs3", ch(["A3", "D4", "Fs4"], 0.18, 0.8), m("B2", 0.16), "Fs3", "A3", m("Fs3", 0.14)] },
                { strum: ["G2", "D3", "Fs3", "B3"], steps: [ch(["G2", "B3"], 0.22, 1.1), m("G2", 0.15), "D3", ch(["Fs3", "B3", "D4"], 0.18, 0.8), m("G2", 0.16), "D3", "Fs3", m("D3", 0.14)] },
                { strum: ["D3", "A3", "D4", "Fs4"], steps: [ch(["D3", "Fs4"], 0.22, 1.1), m("D3", 0.15), "A3", ch(["D4", "Fs4", "A4"], 0.18, 0.8), m("D3", 0.16), "A3", "E4", "Fs4"] },
                { strum: ["A2", "E3", "A3", "Cs4"], steps: [ch(["A2", "Cs4"], 0.22, 1.1), m("A2", 0.15), "E3", ch(["A3", "Cs4", "E4"], 0.18, 0.8), m("A2", 0.16), "E3", "D4", "Cs4"] },
            ],
        },
        {
            id: "open-tuning-pulse",
            title: "Open-Tuning Pulse",
            style: "Focus · 3+3+2 Sparkle",
            timbre: "bright",
            stepSec: 0.19,
            swing: 0.0,
            // Sparkling high-register math-rock 3+3+2 pattern
            bars: [
                { strum: ["F3", "C4", "E4", "A4"], steps: [ch(["F3", "A4"], 0.2, 0.9), "C4", "E4", ch(["F3", "C5"], 0.18, 0.9), "G4", "E4", ch(["C4", "A4"], 0.17, 0.8), "E4"] },
                { strum: ["G3", "D4", "E4", "B4"], steps: [ch(["G3", "B4"], 0.2, 0.9), "D4", "E4", ch(["G3", "D5"], 0.18, 0.9), "B4", "G4", ch(["D4", "E4"], 0.17, 0.8), "B4"] },
                { strum: ["E3", "B3", "D4", "G4"], steps: [ch(["E3", "G4"], 0.2, 0.9), "B3", "D4", ch(["E3", "B4"], 0.18, 0.9), "A4", "G4", ch(["B3", "E4"], 0.17, 0.8), "D4"] },
                { strum: ["A2", "E3", "B3", "C4"], steps: [ch(["A2", "E4"], 0.2, 0.9), "E3", "B3", ch(["A2", "G4"], 0.18, 0.9), "E4", "C4", ch(["B3", "D4"], 0.17, 0.8), "E4"] },
            ],
        },
        {
            id: "flow-state",
            title: "Flow State Loop",
            style: "Focus · Deep Acoustic",
            timbre: "warm",
            stepSec: 0.23,
            swing: 0.015,
            // Warm hypnotic deep-focus chord pulse — steady, calming, zero sudden jumps
            bars: [
                { strum: ["C3", "G3", "B3", "D4", "E4"], steps: [ch(["C3", "D4"], 0.2, 1.4), "G3", "B3", ch(["E4", "G4"], 0.16, 1.0), "G3", "B3", "D4", "G3"] },
                { strum: ["A2", "E3", "G3", "B3", "D4"], steps: [ch(["A2", "B3"], 0.2, 1.4), "E3", "G3", ch(["D4", "E4"], 0.16, 1.0), "E3", "G3", "B3", "E3"] },
                { strum: ["F3", "C4", "E4", "A4"], steps: [ch(["F3", "E4"], 0.2, 1.4), "C4", "E4", ch(["G4", "A4"], 0.15, 1.0), "C4", "E4", "G4", "C4"] },
                { strum: ["E3", "B3", "D4", "G4"], steps: [ch(["E3", "D4"], 0.2, 1.4), "B3", "D4", ch(["E4", "G4"], 0.15, 1.0), "B3", "D4", "E4", "B3"] },
            ],
        },
    ],
};

function createSoftReverbImpulse(ctx, durationSec = 1.7, decay = 2.8) {
    const length = Math.floor(ctx.sampleRate * durationSec);
    const impulse = ctx.createBuffer(2, length, ctx.sampleRate);
    for (let chIdx = 0; chIdx < 2; chIdx += 1) {
        const data = impulse.getChannelData(chIdx);
        let lp = 0;
        for (let i = 0; i < length; i += 1) {
            const t = i / length;
            const env = Math.pow(1 - t, decay);
            const white = Math.random() * 2 - 1;
            lp = lp * 0.72 + white * 0.28;
            data[i] = lp * env * 0.52;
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
        this.ambienceGain = null;
        this.noiseBuffer = null;
        this.pinkNoiseBuffer = null;
        this.emberSource = null;
        this.crackleTimerId = null;
        this.timerId = null;
        this.mode = "chill"; // "chill" | "focus"
        this.trackIdx = 0;
        this.barIdx = 0;
        this.stepIdx = 0;
        this.nextNoteTime = 0;
        this.running = false;
        this.environmentEnabled = true;
        this.focusMode = false;
        this.guitarVolume = 0.45;
        this.envVolume = 0.45;
        this.unlockAttached = false;
        this.state = "stopped"; // "playing" | "blocked" | "stopped"
        this.listeners = new Set();
        this.trackListeners = new Set();
        this.boundUnlock = () => {
            if (!this.running) return;
            this.resumeIfNeeded();
        };
    }

    getPlaylist() {
        return PLAYLISTS[this.mode] || PLAYLISTS.chill;
    }

    onStateChange(cb) {
        this.listeners.add(cb);
        cb(this.state);
        return () => this.listeners.delete(cb);
    }

    onTrackChange(cb) {
        this.trackListeners.add(cb);
        cb(this.getTrackInfo());
        return () => this.trackListeners.delete(cb);
    }

    getTrackInfo() {
        const list = this.getPlaylist();
        const t = list[this.trackIdx % list.length];
        return {
            index: this.trackIdx % list.length,
            total: list.length,
            title: t.title,
            style: t.style,
            id: t.id,
            mode: this.mode,
        };
    }

    emitTrack() {
        const info = this.getTrackInfo();
        for (const cb of this.trackListeners) {
            try {
                cb(info);
            } catch {
                // ignore
            }
        }
    }

    setState(next) {
        if (this.state === next) return;
        this.state = next;
        for (const cb of this.listeners) {
            try {
                cb(next);
            } catch {
                // ignore
            }
        }
    }

    isAmbienceAudible() {
        return this.running && this.environmentEnabled && !this.focusMode;
    }

    syncAmbienceGain() {
        if (!this.ctx || !this.ambienceGain) return;
        const now = this.ctx.currentTime;
        this.ambienceGain.gain.cancelScheduledValues(now);
        if (this.isAmbienceAudible() && this.ctx.state === "running" && this.envVolume > 0.001) {
            this.ambienceGain.gain.setTargetAtTime(Math.max(0.0001, this.envVolume * 0.72), now, 0.08);
            this.startChimneyCrackle();
        } else {
            this.stopChimneyCrackle();
            this.ambienceGain.gain.setTargetAtTime(0.0001, now, 0.06);
        }
    }

    setEnvironmentEnabled(enabled) {
        this.environmentEnabled = Boolean(enabled);
        this.syncAmbienceGain();
    }

    setFocusMode(enabled) {
        const nextFocus = Boolean(enabled);
        if (this.focusMode === nextFocus) return;
        this.focusMode = nextFocus;
        this.mode = nextFocus ? "focus" : "chill";
        this.trackIdx = 0;
        this.barIdx = 0;
        this.stepIdx = 0;
        this.emitTrack();
        this.syncAmbienceGain();
        if (this.ctx && this.running && this.ctx.state === "running") {
            this.nextNoteTime = this.ctx.currentTime + 0.48;
            this.playStrumChord();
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
        dry.gain.value = 0.86;

        const wet = ctx.createGain();
        wet.gain.value = 0.30;

        const convolver = ctx.createConvolver();
        convolver.buffer = createSoftReverbImpulse(ctx);

        const masterFilter = ctx.createBiquadFilter();
        masterFilter.type = "lowpass";
        masterFilter.frequency.value = 3900;
        masterFilter.Q.value = 0.5;

        dry.connect(masterFilter);
        convolver.connect(wet);
        wet.connect(masterFilter);
        masterFilter.connect(master);
        master.connect(ctx.destination);

        const noiseLen = Math.floor(ctx.sampleRate * 0.04);
        const noiseBuf = ctx.createBuffer(1, noiseLen, ctx.sampleRate);
        const nd = noiseBuf.getChannelData(0);
        for (let i = 0; i < noiseLen; i += 1) {
            nd[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / noiseLen, 2.2);
        }

        const pinkLen = ctx.sampleRate * 4;
        const pinkBuf = ctx.createBuffer(1, pinkLen, ctx.sampleRate);
        const pd = pinkBuf.getChannelData(0);
        let b0 = 0;
        let b1 = 0;
        let b2 = 0;
        for (let i = 0; i < pinkLen; i += 1) {
            const white = Math.random() * 2 - 1;
            b0 = 0.997 * b0 + white * 0.029;
            b1 = 0.985 * b1 + white * 0.032;
            b2 = 0.95 * b2 + white * 0.048;
            pd[i] = Math.max(-1, Math.min(1, (b0 + b1 + b2 + white * 0.14) * 1.4));
        }

        const ambienceGain = ctx.createGain();
        ambienceGain.gain.value = 0.0001;
        ambienceGain.connect(ctx.destination);

        this.ctx = ctx;
        this.master = master;
        this.dryGain = dry;
        this.wetGain = convolver;
        this.ambienceGain = ambienceGain;
        this.noiseBuffer = noiseBuf;
        this.pinkNoiseBuffer = pinkBuf;
        return ctx;
    }

    pluckString(freq, when, duration = 1.6, velocity = 0.2, timbre = "steel", muted = false, bendCents = 0) {
        const ctx = this.ctx;
        if (!ctx || !this.dryGain || !this.wetGain || !freq) return;

        // Distinct oscillators & harmonic balance per guitar timbre!
        const osc1 = ctx.createOscillator();
        const osc2 = ctx.createOscillator();
        if (timbre === "nylon") {
            osc1.type = "sine";
            osc2.type = "triangle";
        } else if (timbre === "blues") {
            osc1.type = "triangle";
            osc2.type = "sawtooth";
        } else if (timbre === "bright") {
            osc1.type = "triangle";
            osc2.type = "sine";
        } else if (timbre === "warm") {
            osc1.type = "sine";
            osc2.type = "sine";
        } else {
            // steel
            osc1.type = "triangle";
            osc2.type = "sawtooth";
        }

        osc1.frequency.setValueAtTime(freq, when);
        osc2.frequency.setValueAtTime(timbre === "bright" ? freq * 3 : freq * 2, when);

        if (bendCents !== 0) {
            osc1.detune.setValueAtTime(bendCents, when);
            osc1.detune.exponentialRampToValueAtTime(0.1, when + 0.085);
        } else {
            osc1.detune.setValueAtTime(timbre === "steel" ? 4.0 : 2.2, when);
            osc1.detune.exponentialRampToValueAtTime(0.2, when + 0.075);
        }

        const osc2Gain = ctx.createGain();
        const harmLevel =
            timbre === "steel" ? 0.09 : timbre === "blues" ? 0.055 : timbre === "bright" ? 0.14 : timbre === "nylon" ? 0.22 : 0.12;
        osc2Gain.gain.setValueAtTime(muted ? harmLevel * 0.4 : harmLevel, when);
        osc2Gain.gain.exponentialRampToValueAtTime(0.008, when + duration * 0.45);

        const filter = ctx.createBiquadFilter();
        filter.type = "lowpass";
        filter.Q.value = timbre === "steel" ? 1.5 : timbre === "bright" ? 1.8 : 0.9;

        const peakFreq = muted
            ? Math.min(900, freq * 2.5)
            : timbre === "steel"
            ? Math.min(4000, freq * 7.5 + 1150)
            : timbre === "bright"
            ? Math.min(4600, freq * 8.0 + 1400)
            : timbre === "blues"
            ? Math.min(2800, freq * 5.2 + 780)
            : timbre === "warm"
            ? Math.min(1800, freq * 3.4 + 460)
            : Math.min(2300, freq * 4.2 + 540);
        const tailFreq = muted ? 240 : timbre === "warm" ? Math.max(340, freq * 1.6) : Math.max(460, freq * 2.2);

        filter.frequency.setValueAtTime(peakFreq, when);
        filter.frequency.exponentialRampToValueAtTime(tailFreq, when + (muted ? 0.06 : 0.30));

        const env = ctx.createGain();
        const effDur = muted ? 0.11 : duration;
        env.gain.setValueAtTime(0.0001, when);
        env.gain.linearRampToValueAtTime(velocity, when + (timbre === "nylon" ? 0.015 : 0.007));
        env.gain.exponentialRampToValueAtTime(velocity * (muted ? 0.12 : 0.36), when + (muted ? 0.04 : 0.24));
        env.gain.exponentialRampToValueAtTime(0.0001, when + effDur);

        osc1.connect(filter);
        osc2.connect(osc2Gain);
        osc2Gain.connect(filter);
        filter.connect(env);
        env.connect(this.dryGain);
        if (!muted) env.connect(this.wetGain);

        if (this.noiseBuffer) {
            const noise = ctx.createBufferSource();
            noise.buffer = this.noiseBuffer;
            const nFilter = ctx.createBiquadFilter();
            nFilter.type = "bandpass";
            nFilter.frequency.value = muted ? 950 : timbre === "steel" || timbre === "bright" ? 3100 : 1900;
            nFilter.Q.value = muted ? 2.2 : 1.4;
            const nGain = ctx.createGain();
            nGain.gain.setValueAtTime(velocity * (muted ? 0.34 : 0.16), when);
            nGain.gain.exponentialRampToValueAtTime(0.0001, when + (muted ? 0.025 : 0.032));
            noise.connect(nFilter);
            nFilter.connect(nGain);
            nGain.connect(env);
            noise.start(when);
            noise.stop(when + 0.045);
        }

        osc1.start(when);
        osc2.start(when);
        osc1.stop(when + effDur + 0.05);
        osc2.stop(when + effDur + 0.05);
    }

    setGuitarVolume(nextVol) {
        const clamped = Math.max(0, Math.min(1, Number(nextVol)));
        if (Number.isNaN(clamped)) return;
        this.guitarVolume = clamped;
        if (this.ctx && this.master && this.running && this.ctx.state === "running") {
            const now = this.ctx.currentTime;
            this.master.gain.cancelScheduledValues(now);
            this.master.gain.setTargetAtTime(Math.max(0.0001, clamped * 0.85), now, 0.045);
        }
    }

    setEnvVolume(nextVol) {
        const clamped = Math.max(0, Math.min(1, Number(nextVol)));
        if (Number.isNaN(clamped)) return;
        this.envVolume = clamped;
        this.syncAmbienceGain();
    }

    setVolume(nextVol) {
        this.setGuitarVolume(nextVol);
    }

    startChimneyCrackle() {
        const ctx = this.ctx;
        if (!ctx || !this.ambienceGain || !this.pinkNoiseBuffer || !this.isAmbienceAudible()) return;

        if (!this.emberSource) {
            const src = ctx.createBufferSource();
            src.buffer = this.pinkNoiseBuffer;
            src.loop = true;

            const lp = ctx.createBiquadFilter();
            lp.type = "lowpass";
            lp.frequency.value = 165;
            lp.Q.value = 0.7;

            const g = ctx.createGain();
            g.gain.value = 0.055;

            const pan = ctx.createStereoPanner ? ctx.createStereoPanner() : null;
            if (pan) pan.pan.value = -0.62;

            src.connect(lp);
            lp.connect(g);
            if (pan) {
                g.connect(pan);
                pan.connect(this.ambienceGain);
            } else {
                g.connect(this.ambienceGain);
            }
            src.start();
            this.emberSource = src;
        }

        if (!this.crackleTimerId) {
            const schedulePop = () => {
                if (!this.isAmbienceAudible() || !this.ctx || this.ctx.state !== "running") return;
                this.triggerFirePop();
                const nextMs = 140 + Math.floor(Math.random() * 1150);
                this.crackleTimerId = window.setTimeout(schedulePop, nextMs);
            };
            this.crackleTimerId = window.setTimeout(schedulePop, 260);
        }
    }

    stopChimneyCrackle() {
        if (this.crackleTimerId) {
            window.clearTimeout(this.crackleTimerId);
            this.crackleTimerId = null;
        }
    }

    triggerFirePop() {
        const ctx = this.ctx;
        if (!ctx || !this.ambienceGain || !this.noiseBuffer || !this.isAmbienceAudible()) return;
        const now = ctx.currentTime;
        const count = Math.random() < 0.32 ? 2 : 1;

        for (let i = 0; i < count; i += 1) {
            const when = now + i * (0.018 + Math.random() * 0.045);
            const isWarmPop = Math.random() < 0.35;

            const src = ctx.createBufferSource();
            src.buffer = this.noiseBuffer;

            const filt = ctx.createBiquadFilter();
            filt.type = isWarmPop ? "bandpass" : "highpass";
            filt.frequency.value = isWarmPop ? 520 + Math.random() * 520 : 1900 + Math.random() * 2400;
            filt.Q.value = isWarmPop ? 2.2 : 1.1;

            const env = ctx.createGain();
            const peak = isWarmPop ? 0.14 + Math.random() * 0.11 : 0.08 + Math.random() * 0.12;
            const dur = isWarmPop ? 0.028 : 0.008 + Math.random() * 0.009;
            env.gain.setValueAtTime(0.0001, when);
            env.gain.linearRampToValueAtTime(peak, when + 0.0015);
            env.gain.exponentialRampToValueAtTime(0.0001, when + dur);

            const pan = ctx.createStereoPanner ? ctx.createStereoPanner() : null;
            if (pan) pan.pan.value = -0.68 + Math.random() * 0.18;

            src.connect(filt);
            filt.connect(env);
            if (pan) {
                env.connect(pan);
                pan.connect(this.ambienceGain);
            } else {
                env.connect(this.ambienceGain);
            }
            src.start(when);
            src.stop(when + dur + 0.01);
        }
    }

    playWindGust(durationSec = 2.9, dir = 1) {
        if (!this.isAmbienceAudible() || !this.ctx || this.ctx.state !== "running" || !this.ambienceGain || !this.pinkNoiseBuffer) {
            return;
        }
        const ctx = this.ctx;
        const now = ctx.currentTime;
        const dur = Math.max(1.8, Math.min(4.2, durationSec));

        const src = ctx.createBufferSource();
        src.buffer = this.pinkNoiseBuffer;
        src.loop = true;

        const bp = ctx.createBiquadFilter();
        bp.type = "bandpass";
        bp.Q.value = 1.9;
        bp.frequency.setValueAtTime(210, now);
        bp.frequency.exponentialRampToValueAtTime(540 + Math.random() * 140, now + dur * 0.42);
        bp.frequency.exponentialRampToValueAtTime(195, now + dur);

        const lp = ctx.createBiquadFilter();
        lp.type = "lowpass";
        lp.frequency.value = 1300;

        const env = ctx.createGain();
        env.gain.setValueAtTime(0.0001, now);
        env.gain.linearRampToValueAtTime(0.24, now + dur * 0.28);
        env.gain.linearRampToValueAtTime(0.16, now + dur * 0.58);
        env.gain.exponentialRampToValueAtTime(0.0001, now + dur);

        const pan = ctx.createStereoPanner ? ctx.createStereoPanner() : null;
        if (pan) {
            pan.pan.setValueAtTime(dir >= 0 ? -0.68 : 0.68, now);
            pan.pan.linearRampToValueAtTime(dir >= 0 ? 0.68 : -0.68, now + dur);
        }

        src.connect(bp);
        bp.connect(lp);
        lp.connect(env);
        if (pan) {
            env.connect(pan);
            pan.connect(this.ambienceGain);
        } else {
            env.connect(this.ambienceGain);
        }

        src.start(now, Math.random() * 2.5);
        src.stop(now + dur + 0.08);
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
        const list = this.getPlaylist();
        const track = list[this.trackIdx % list.length];
        const lookAhead = 0.28;

        while (this.nextNoteTime < this.ctx.currentTime + lookAhead) {
            const bar = track.bars[this.barIdx % track.bars.length];
            const step = bar.steps[this.stepIdx % bar.steps.length];
            const swingDelay = this.stepIdx % 2 === 1 ? track.swing : 0;
            const humanize = (Math.random() - 0.5) * 0.008;
            const when = Math.max(this.ctx.currentTime, this.nextNoteTime + swingDelay + humanize);

            if (step) {
                if (typeof step === "string") {
                    this.pluckString(NOTE_HZ[step], when, 1.5, 0.16, track.timbre, false, 0);
                } else {
                    const notes = step.notes || [];
                    notes.forEach((n, idx) => {
                        this.pluckString(
                            NOTE_HZ[n],
                            when + idx * 0.014,
                            step.dur || 1.4,
                            (step.vel || 0.18) - idx * 0.012,
                            track.timbre,
                            Boolean(step.mute),
                            step.bend || 0
                        );
                    });
                }
            }

            this.nextNoteTime += track.stepSec;
            this.stepIdx += 1;
            if (this.stepIdx >= bar.steps.length) {
                this.stepIdx = 0;
                this.barIdx = (this.barIdx + 1) % track.bars.length;
            }
        }
    }

    async resumeIfNeeded() {
        const ctx = this.ensureGraph();
        if (!ctx || !this.running) return;
        try {
            if (ctx.state === "suspended") await ctx.resume();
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
            this.master.gain.linearRampToValueAtTime(Math.max(0.0001, this.guitarVolume * 0.85), now + 0.3);
            if (this.nextNoteTime < now) this.nextNoteTime = now + 0.05;
            if (!this.timerId) {
                this.timerId = window.setInterval(() => this.schedule(), 80);
            }
            this.schedule();
            this.syncAmbienceGain();
            this.setState("playing");
        } else if (this.running) {
            this.setState("blocked");
            this.attachUnlockListeners();
        }
    }

    start() {
        if (this.running) {
            if (this.ctx && this.ctx.state !== "running") this.resumeIfNeeded();
            return;
        }
        this.running = true;
        this.resumeIfNeeded();
    }

    stop() {
        this.running = false;
        this.detachUnlockListeners();
        this.stopChimneyCrackle();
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
        if (this.ctx && this.ambienceGain) {
            const now = this.ctx.currentTime;
            this.ambienceGain.gain.cancelScheduledValues(now);
            this.ambienceGain.gain.setValueAtTime(Math.max(0.0001, this.ambienceGain.gain.value), now);
            this.ambienceGain.gain.exponentialRampToValueAtTime(0.0001, now + 0.18);
        }
        this.setState("stopped");
    }

    nextTrack() {
        const list = this.getPlaylist();
        this.trackIdx = (this.trackIdx + 1) % list.length;
        this.barIdx = 0;
        this.stepIdx = 0;
        this.emitTrack();
        const ctx = this.ensureGraph();
        if (ctx) {
            this.nextNoteTime = ctx.currentTime + 0.5;
            this.playStrumChord();
            if (this.running && ctx.state !== "running") this.resumeIfNeeded();
        }
        return this.getTrackInfo();
    }

    prevTrack() {
        const list = this.getPlaylist();
        this.trackIdx = (this.trackIdx - 1 + list.length) % list.length;
        this.barIdx = 0;
        this.stepIdx = 0;
        this.emitTrack();
        const ctx = this.ensureGraph();
        if (ctx) {
            this.nextNoteTime = ctx.currentTime + 0.5;
            this.playStrumChord();
            if (this.running && ctx.state !== "running") this.resumeIfNeeded();
        }
        return this.getTrackInfo();
    }

    playStrumChord() {
        const ctx = this.ensureGraph();
        if (!ctx) return;
        const trigger = () => {
            if (!this.running && this.master) {
                const now = ctx.currentTime;
                this.master.gain.cancelScheduledValues(now);
                this.master.gain.setValueAtTime(Math.max(0.0001, this.guitarVolume * 0.8), now);
            }
            const list = this.getPlaylist();
            const track = list[this.trackIdx % list.length];
            const bar = track.bars[this.barIdx % track.bars.length];
            const now = ctx.currentTime + 0.01;
            bar.strum.forEach((n, i) => {
                this.pluckString(NOTE_HZ[n], now + i * 0.04, 2.0, 0.2 - i * 0.012, track.timbre, false, 0);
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
