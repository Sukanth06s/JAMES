// Smooth ambient rooftop acoustic guitar synthesizer using Web Audio API.
// Zero external audio assets — 4 distinct fingerpicked acoustic tracks; clicking Spidey
// switches smoothly to the next song with a warm strum chord in the new key.

const NOTE_HZ = {
    A2: 110.0,
    Bb2: 116.54,
    B2: 123.47,
    C3: 130.81,
    D3: 146.83,
    E3: 164.81,
    F3: 174.61,
    Fs3: 185.0,
    G3: 196.0,
    A3: 220.0,
    Bb3: 233.08,
    B3: 246.94,
    C4: 261.63,
    Cs4: 277.18,
    D4: 293.66,
    E4: 329.63,
    F4: 349.23,
    Fs4: 369.99,
    G4: 392.0,
    A4: 440.0,
    Bb4: 466.16,
    B4: 493.88,
    C5: 523.25,
    D5: 587.33,
    E5: 659.25,
};

const TRACKS = [
    {
        id: "rooftop-dusk",
        title: "Rooftop Dusk",
        stepSec: 0.41,
        phrases: [
            [
                { notes: ["A2", "E3", "G3", "C4", "E4", "C4", "G3", "B3"], strum: ["A2", "E3", "G3", "C4", "E4"] }, // Am7
                { notes: ["F3", "C4", "E4", "A4", "E4", "C4", "E4", "A3"], strum: ["F3", "C4", "E4", "A4"] },       // Fmaj7
                { notes: ["C3", "G3", "B3", "E4", "B3", "G3", "B3", "D4"], strum: ["C3", "G3", "B3", "E4"] },       // Cmaj7
                { notes: ["G3", "D4", "E4", "B3", "A3", "B3", "D4", "G3"], strum: ["G3", "B3", "D4", "E4"] },       // G6
            ],
            [
                { notes: ["A2", "E3", "C4", "G4", "E4", "C4", "D4", "B3"], strum: ["A2", "E3", "C4", "E4", "G4"] },
                { notes: ["F3", "C4", "A4", "E4", "C4", "G4", "E4", "C4"], strum: ["F3", "C4", "E4", "A4"] },
                { notes: ["C3", "G3", "E4", "C5", "B4", "G4", "E4", "G3"], strum: ["C3", "G3", "B3", "E4", "G4"] },
                { notes: ["G3", "B3", "D4", "E4", "D4", "B3", "A3", "B3"], strum: ["G3", "B3", "D4", "E4"] },
            ],
        ],
    },
    {
        id: "neon-rain",
        title: "Neon Rain",
        stepSec: 0.44,
        phrases: [
            [
                { notes: ["E3", "B3", "Fs4", "G4", "B3", "E4", "Fs4", "D4"], strum: ["E3", "B3", "E4", "Fs4", "G4"] }, // Em9
                { notes: ["C3", "G3", "B3", "E4", "G4", "E4", "B3", "G3"], strum: ["C3", "G3", "B3", "E4"] },          // Cmaj7
                { notes: ["G3", "D4", "Fs4", "B4", "Fs4", "D4", "G4", "D4"], strum: ["G3", "D4", "Fs4", "B4"] },       // Gmaj7
                { notes: ["D3", "A3", "B3", "Fs4", "E4", "D4", "A3", "B3"], strum: ["D3", "A3", "B3", "Fs4"] },        // D6
            ],
            [
                { notes: ["E3", "B3", "G4", "B4", "Fs4", "E4", "B3", "G3"], strum: ["E3", "B3", "G4", "B4"] },
                { notes: ["C3", "G3", "E4", "B4", "G4", "E4", "D4", "B3"], strum: ["C3", "G3", "B3", "E4", "G4"] },
                { notes: ["G3", "D4", "B4", "D5", "B4", "Fs4", "G4", "D4"], strum: ["G3", "D4", "Fs4", "B4"] },
                { notes: ["D3", "A3", "Fs4", "E4", "D4", "B3", "A3", "Fs3"], strum: ["D3", "A3", "D4", "Fs4"] },
            ],
        ],
    },
    {
        id: "golden-hour",
        title: "Golden Hour",
        stepSec: 0.37,
        phrases: [
            [
                { notes: ["C3", "G3", "B3", "E4", "D4", "E4", "G4", "E4"], strum: ["C3", "G3", "B3", "E4"] },       // Cmaj7
                { notes: ["A2", "E3", "G3", "B3", "C4", "E4", "B3", "G3"], strum: ["A2", "E3", "G3", "B3", "C4"] }, // Am9
                { notes: ["F3", "C4", "E4", "G4", "A4", "G4", "E4", "C4"], strum: ["F3", "C4", "E4", "A4"] },       // Fmaj9
                { notes: ["G3", "D4", "E4", "F4", "E4", "D4", "B3", "G3"], strum: ["G3", "B3", "D4", "E4"] },       // G13
            ],
            [
                { notes: ["C3", "E4", "G4", "C5", "B4", "G4", "E4", "B3"], strum: ["C3", "G3", "E4", "G4", "C5"] },
                { notes: ["A2", "E3", "C4", "G4", "E4", "C4", "D4", "E4"], strum: ["A2", "E3", "C4", "G4"] },
                { notes: ["F3", "C4", "A4", "C5", "A4", "G4", "E4", "C4"], strum: ["F3", "C4", "E4", "A4"] },
                { notes: ["G3", "B3", "E4", "G4", "F4", "E4", "D4", "B3"], strum: ["G3", "B3", "D4", "E4", "G4"] },
            ],
        ],
    },
    {
        id: "sakura-midnight",
        title: "Sakura Midnight",
        stepSec: 0.46,
        phrases: [
            [
                { notes: ["D3", "A3", "C4", "E4", "F4", "E4", "C4", "A3"], strum: ["D3", "A3", "C4", "E4", "F4"] },   // Dm9
                { notes: ["Bb2", "F3", "A3", "D4", "F4", "D4", "A3", "F3"], strum: ["Bb2", "F3", "A3", "D4"] },       // Bbmaj7
                { notes: ["F3", "C4", "E4", "A4", "G4", "E4", "C4", "A3"], strum: ["F3", "C4", "E4", "A4"] },         // Fmaj7
                { notes: ["A2", "E3", "G3", "D4", "Cs4", "A3", "E3", "G3"], strum: ["A2", "E3", "G3", "Cs4"] },       // A7sus4->A7
            ],
            [
                { notes: ["D3", "A3", "F4", "A4", "G4", "F4", "E4", "C4"], strum: ["D3", "A3", "C4", "F4", "A4"] },
                { notes: ["Bb2", "F3", "D4", "A4", "F4", "D4", "C4", "A3"], strum: ["Bb2", "F3", "A3", "D4", "F4"] },
                { notes: ["F3", "C4", "A4", "C5", "A4", "E4", "F4", "C4"], strum: ["F3", "C4", "E4", "A4"] },
                { notes: ["A2", "E3", "D4", "G4", "E4", "Cs4", "E4", "A3"], strum: ["A2", "E3", "G3", "Cs4"] },
            ],
        ],
    },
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
        this.ambienceGain = null;
        this.noiseBuffer = null;
        this.pinkNoiseBuffer = null;
        this.emberSource = null;
        this.crackleTimerId = null;
        this.timerId = null;
        this.trackIdx = 0;
        this.stepIdx = 0;
        this.barIdx = 0;
        this.phraseIdx = 0;
        this.nextNoteTime = 0;
        this.running = false;
        this.volume = 0.45;
        this.unlockAttached = false;
        this.state = "stopped"; // "playing" | "blocked" | "stopped"
        this.listeners = new Set();
        this.trackListeners = new Set();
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

    onTrackChange(cb) {
        this.trackListeners.add(cb);
        cb(this.getTrackInfo());
        return () => this.trackListeners.delete(cb);
    }

    getTrackInfo() {
        return {
            index: this.trackIdx,
            total: TRACKS.length,
            title: TRACKS[this.trackIdx].title,
            id: TRACKS[this.trackIdx].id,
        };
    }

    emitTrack() {
        const info = this.getTrackInfo();
        for (const cb of this.trackListeners) {
            try {
                cb(info);
            } catch {
                // ignore listener error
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

        const noiseLen = Math.floor(ctx.sampleRate * 0.04);
        const noiseBuf = ctx.createBuffer(1, noiseLen, ctx.sampleRate);
        const nd = noiseBuf.getChannelData(0);
        for (let i = 0; i < noiseLen; i += 1) {
            nd[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / noiseLen, 2.2);
        }

        // 4-second looping soft pink/warm noise buffer for wind gusts & chimney ember bed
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

    pluckString(freq, when, duration = 2.1, velocity = 0.24) {
        const ctx = this.ctx;
        if (!ctx || !this.dryGain || !this.wetGain || !freq) return;

        const osc1 = ctx.createOscillator();
        const osc2 = ctx.createOscillator();
        osc1.type = "triangle";
        osc2.type = "sine";
        osc1.frequency.setValueAtTime(freq, when);
        osc2.frequency.setValueAtTime(freq * 2, when);

        osc1.detune.setValueAtTime(3.2, when);
        osc1.detune.exponentialRampToValueAtTime(0.2, when + 0.09);

        const osc2Gain = ctx.createGain();
        osc2Gain.gain.setValueAtTime(0.18, when);
        osc2Gain.gain.exponentialRampToValueAtTime(0.02, when + duration * 0.48);

        const filter = ctx.createBiquadFilter();
        filter.type = "lowpass";
        filter.Q.value = 1.2;
        const brightPeak = Math.min(3200, freq * 6.5 + 900);
        filter.frequency.setValueAtTime(brightPeak, when);
        filter.frequency.exponentialRampToValueAtTime(Math.max(460, freq * 2.1), when + 0.34);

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
            if (this.ambienceGain) {
                this.ambienceGain.gain.cancelScheduledValues(now);
                this.ambienceGain.gain.setTargetAtTime(Math.max(0.0001, clamped * 0.72), now, 0.06);
            }
        }
    }

    // Cozy stereo rooftop chimney hearth: subtle low ember bed + random wood snaps/pops
    startChimneyCrackle() {
        const ctx = this.ctx;
        if (!ctx || !this.ambienceGain || !this.pinkNoiseBuffer) return;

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
            if (pan) pan.pan.value = -0.62; // matches chimney perched top-left!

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
                if (!this.running || !this.ctx || this.ctx.state !== "running") return;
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
        if (!ctx || !this.ambienceGain || !this.noiseBuffer) return;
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

    // Airy stereo rolling breeze synced with each pixelated wind gust!
    playWindGust(durationSec = 2.9, dir = 1) {
        if (!this.running || !this.ctx || this.ctx.state !== "running" || !this.ambienceGain || !this.pinkNoiseBuffer) {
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
        const track = TRACKS[this.trackIdx];
        const lookAhead = 0.28;
        while (this.nextNoteTime < this.ctx.currentTime + lookAhead) {
            const phrase = track.phrases[this.phraseIdx];
            const bar = phrase[this.barIdx];
            const noteName = bar.notes[this.stepIdx];
            const freq = NOTE_HZ[noteName];

            const isBass = this.stepIdx === 0;
            const isAccent = this.stepIdx === 3;
            const vel = isBass ? 0.26 : isAccent ? 0.19 : 0.13 + (this.stepIdx % 2 === 0 ? 0.02 : 0);
            const dur = isBass ? 3.2 : 2.1;
            const humanize = (this.stepIdx % 2 === 1 ? 0.014 : 0) + (Math.random() - 0.5) * 0.008;

            this.pluckString(freq, Math.max(this.ctx.currentTime, this.nextNoteTime + humanize), dur, vel);

            this.nextNoteTime += track.stepSec;
            this.stepIdx += 1;
            if (this.stepIdx >= bar.notes.length) {
                this.stepIdx = 0;
                this.barIdx += 1;
                if (this.barIdx >= phrase.length) {
                    this.barIdx = 0;
                    this.phraseIdx = (this.phraseIdx + 1) % track.phrases.length;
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
            if (this.ambienceGain) {
                this.ambienceGain.gain.cancelScheduledValues(now);
                this.ambienceGain.gain.setValueAtTime(Math.max(0.0001, this.ambienceGain.gain.value), now);
                this.ambienceGain.gain.linearRampToValueAtTime(Math.max(0.0001, this.volume * 0.72), now + 0.45);
            }
            if (this.nextNoteTime < now) {
                this.nextNoteTime = now + 0.06;
            }
            if (!this.timerId) {
                this.timerId = window.setInterval(() => this.schedule(), 85);
            }
            this.schedule();
            this.startChimneyCrackle();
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

    // Switch to the next song in the acoustic playlist & strum its opening chord!
    nextTrack() {
        this.trackIdx = (this.trackIdx + 1) % TRACKS.length;
        this.phraseIdx = 0;
        this.barIdx = 0;
        this.stepIdx = 0;
        this.emitTrack();

        const ctx = this.ensureGraph();
        if (ctx) {
            this.nextNoteTime = ctx.currentTime + 0.55;
            this.playStrumChord();
            if (this.running && ctx.state !== "running") {
                this.resumeIfNeeded();
            }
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
                this.master.gain.setValueAtTime(Math.max(0.0001, this.volume * 0.8), now);
            }
            const track = TRACKS[this.trackIdx];
            const bar = track.phrases[this.phraseIdx][this.barIdx];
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
