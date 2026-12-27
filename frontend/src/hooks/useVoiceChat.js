import { useCallback, useEffect, useRef, useState } from "react";

const WS_VOICE_URL = "ws://127.0.0.1:8000/ws/voice";

export function useVoiceChat({
  conversation,
  modelTier,
  llmProvider = "groq",
  ollamaModel = "",
  geminiModel = "",
  onTranscript,
  onResponse,
  onMemoryResult,
}) {
  const [voiceActive, setVoiceActive] = useState(false);
  const [voiceState, setVoiceState] = useState("idle");
  const [voiceError, setVoiceError] = useState("");
  const [liveTranscript, setLiveTranscript] = useState("");

  const wsRef = useRef(null);
  const captureCtxRef = useRef(null);
  const playbackCtxRef = useRef(null);
  const streamRef = useRef(null);
  const workletRef = useRef(null);

  const sessionNonceRef = useRef(0);
  const voiceActiveRef = useRef(false);
  const voiceStateRef = useRef("idle");
  const currentTurnIdRef = useRef(0);
  const ttsDoneTurnRef = useRef(null);
  const ttsFormatRef = useRef({ sampleRate: 24000, channels: 1 });
  const nextPlayTimeRef = useRef(0);
  const scheduledSourcesRef = useRef(new Set());

  const conversationRef = useRef(conversation);
  const modelTierRef = useRef(modelTier);
  const llmProviderRef = useRef(llmProvider);
  const ollamaModelRef = useRef(ollamaModel);
  const geminiModelRef = useRef(geminiModel);
  const onTranscriptRef = useRef(onTranscript);
  const onResponseRef = useRef(onResponse);
  const onMemoryResultRef = useRef(onMemoryResult);

  useEffect(() => {
    conversationRef.current = conversation;
    modelTierRef.current = modelTier;
    llmProviderRef.current = llmProvider;
    ollamaModelRef.current = ollamaModel;
    geminiModelRef.current = geminiModel;
    onTranscriptRef.current = onTranscript;
    onResponseRef.current = onResponse;
    onMemoryResultRef.current = onMemoryResult;
  }, [conversation, modelTier, llmProvider, ollamaModel, geminiModel, onTranscript, onResponse, onMemoryResult]);

  const notifyPlaybackEnded = useCallback((turnId) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({ type: "playback_ended", turn_id: turnId })
      );
    }
  }, []);

  const flushPlayback = useCallback(() => {
    for (const source of scheduledSourcesRef.current) {
      try {
        source.onended = null;
        source.stop();
        source.disconnect();
      } catch {
        // ignore already-stopped nodes
      }
    }
    scheduledSourcesRef.current.clear();
    nextPlayTimeRef.current = 0;
    ttsDoneTurnRef.current = null;
  }, []);

  const ensurePlaybackContext = useCallback(() => {
    const rate = ttsFormatRef.current.sampleRate || 24000;
    if (!playbackCtxRef.current || playbackCtxRef.current.state === "closed") {
      try {
        playbackCtxRef.current = new AudioContext({ sampleRate: rate });
      } catch {
        playbackCtxRef.current = new AudioContext();
      }
    }
    if (playbackCtxRef.current.state === "suspended") {
      playbackCtxRef.current.resume().catch(() => {});
    }
    return playbackCtxRef.current;
  }, []);

  const schedulePcmChunk = useCallback(
    (arrayBuffer) => {
      if (arrayBuffer.byteLength <= 8) {
        return;
      }
      const view = new DataView(arrayBuffer);
      const turnId = view.getUint32(0, true);
      if (turnId !== currentTurnIdRef.current) {
        return;
      }

      const pcmByteLen = arrayBuffer.byteLength - 8;
      const sampleCount = Math.floor(pcmByteLen / 2);
      if (sampleCount <= 0) {
        return;
      }

      const int16 = new Int16Array(arrayBuffer, 8, sampleCount);
      const ctx = ensurePlaybackContext();
      const rate = ttsFormatRef.current.sampleRate || 24000;
      const audioBuffer = ctx.createBuffer(1, sampleCount, rate);
      const floatData = audioBuffer.getChannelData(0);
      for (let i = 0; i < sampleCount; i++) {
        floatData[i] = int16[i] / 32768.0;
      }

      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      source.connect(ctx.destination);

      const now = ctx.currentTime;
      if (nextPlayTimeRef.current < now + 0.02) {
        nextPlayTimeRef.current = now + 0.1;
      }
      const startTime = nextPlayTimeRef.current;
      nextPlayTimeRef.current = startTime + audioBuffer.duration;

      scheduledSourcesRef.current.add(source);
      source.onended = () => {
        scheduledSourcesRef.current.delete(source);
        if (
          scheduledSourcesRef.current.size === 0 &&
          ttsDoneTurnRef.current === turnId &&
          turnId === currentTurnIdRef.current
        ) {
          nextPlayTimeRef.current = 0;
          notifyPlaybackEnded(turnId);
        }
      };
      source.start(startTime);
    },
    [ensurePlaybackContext, notifyPlaybackEnded]
  );

  const stopVoice = useCallback((closePlaybackCtx = false) => {
    sessionNonceRef.current += 1;
    voiceActiveRef.current = false;
    flushPlayback();

    if (workletRef.current) {
      workletRef.current.disconnect();
      workletRef.current = null;
    }
    if (captureCtxRef.current) {
      captureCtxRef.current.close().catch(() => {});
      captureCtxRef.current = null;
    }
    if (closePlaybackCtx && playbackCtxRef.current) {
      playbackCtxRef.current.close().catch(() => {});
      playbackCtxRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (wsRef.current) {
      if (wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: "stop" }));
      }
      wsRef.current.close();
      wsRef.current = null;
    }

    setVoiceActive(false);
    voiceStateRef.current = "idle";
    setVoiceState("idle");
    setLiveTranscript("");
  }, [flushPlayback]);

  const startVoice = useCallback(
    async (initialMode = "wake", { silent = false } = {}) => {
      if (voiceActiveRef.current || wsRef.current) {
        return true;
      }
      const myNonce = ++sessionNonceRef.current;
      if (!silent) {
        setVoiceError("");
      }

      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
            channelCount: 1,
            sampleRate: 16000,
          },
        });
        if (myNonce !== sessionNonceRef.current) {
          stream.getTracks().forEach((t) => t.stop());
          return false;
        }
        streamRef.current = stream;

        let captureCtx;
        try {
          captureCtx = new AudioContext({ sampleRate: 16000 });
        } catch {
          captureCtx = new AudioContext();
        }
        if (captureCtx.state === "suspended") {
          await Promise.race([
            captureCtx.resume().catch(() => {}),
            new Promise((resolve) => setTimeout(resolve, 250)),
          ]);
        }
        if (captureCtx.state !== "running") {
          captureCtx.close().catch(() => {});
          stream.getTracks().forEach((t) => t.stop());
          streamRef.current = null;
          return false;
        }
        if (myNonce !== sessionNonceRef.current) {
          captureCtx.close().catch(() => {});
          stream.getTracks().forEach((t) => t.stop());
          return false;
        }
        captureCtxRef.current = captureCtx;
        await captureCtx.audioWorklet.addModule("/pcm-processor.js");

        ensurePlaybackContext();

        const source = captureCtx.createMediaStreamSource(stream);
        const workletNode = new AudioWorkletNode(captureCtx, "pcm-processor");
        workletRef.current = workletNode;

        const ws = new WebSocket(WS_VOICE_URL);
        ws.binaryType = "arraybuffer";
        wsRef.current = ws;

        ws.onopen = () => {
          if (myNonce !== sessionNonceRef.current) {
            ws.close();
            return;
          }
          voiceActiveRef.current = true;
          setVoiceActive(true);
          ws.send(
            JSON.stringify({
              type: "config",
              mode: initialMode,
              conversation: conversationRef.current.map(({ role, content }) => ({
                role,
                content,
              })),
              model_tier: modelTierRef.current,
              llm_provider: llmProviderRef.current,
              ollama_model: ollamaModelRef.current,
              gemini_model: geminiModelRef.current,
            })
          );
        };

        ws.onmessage = (event) => {
          if (event.data instanceof ArrayBuffer) {
            schedulePcmChunk(event.data);
            return;
          }

          const msg = JSON.parse(event.data);
          if (msg.type === "tts_format") {
            ttsFormatRef.current = {
              sampleRate: msg.sample_rate || 24000,
              channels: msg.channels || 1,
            };
          } else if (msg.type === "state") {
            if (typeof msg.turn_id === "number") {
              currentTurnIdRef.current = msg.turn_id;
            }
            voiceStateRef.current = msg.state;
            setVoiceState(msg.state);
            if (msg.state === "idle" || msg.state === "wake_listening") {
              setLiveTranscript("");
            }
          } else if (msg.type === "partial_transcript") {
            setLiveTranscript(msg.text || "");
          } else if (msg.type === "transcript") {
            if (typeof msg.turn_id === "number") {
              currentTurnIdRef.current = msg.turn_id;
            }
            setLiveTranscript("");
            onTranscriptRef.current?.(msg.text);
          } else if (msg.type === "response") {
            onResponseRef.current?.(msg);
          } else if (msg.type === "memory_result") {
            onMemoryResultRef.current?.(msg.result);
          } else if (msg.type === "tts_done") {
            const tid = msg.turn_id;
            ttsDoneTurnRef.current = tid;
            if (
              scheduledSourcesRef.current.size === 0 &&
              tid === currentTurnIdRef.current
            ) {
              nextPlayTimeRef.current = 0;
              notifyPlaybackEnded(tid);
            }
          } else if (msg.type === "turn_cancelled") {
            if (msg.turn_id == null || msg.turn_id === currentTurnIdRef.current) {
              flushPlayback();
            }
          } else if (msg.type === "error") {
            setVoiceError(msg.message || "Voice pipeline error.");
          }
        };

        ws.onerror = () => {
          if (!silent) {
            setVoiceError("Voice WebSocket connection failed.");
          }
          stopVoice();
        };

        ws.onclose = () => {
          if (myNonce === sessionNonceRef.current) {
            voiceActiveRef.current = false;
            voiceStateRef.current = "idle";
            setVoiceActive(false);
            setVoiceState("idle");
          }
        };

        workletNode.port.onmessage = (event) => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(event.data);
          }
        };

        source.connect(workletNode);
        return true;
      } catch (err) {
        if (!silent) {
          setVoiceError(err.message || "Microphone access failed.");
        }
        stopVoice();
        return false;
      }
    },
    [ensurePlaybackContext, flushPlayback, notifyPlaybackEnded, schedulePcmChunk, stopVoice]
  );

  useEffect(() => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({
          type: "config",
          conversation: conversationRef.current.map(({ role, content }) => ({
            role,
            content,
          })),
          model_tier: modelTierRef.current,
          llm_provider: llmProviderRef.current,
          ollama_model: ollamaModelRef.current,
          gemini_model: geminiModelRef.current,
        })
      );
    }
  }, [conversation, modelTier, llmProvider, ollamaModel, geminiModel]);

  useEffect(() => {
    return () => {
      stopVoice(true);
    };
  }, [stopVoice]);

  const toggleRecognition = useCallback(() => {
    ensurePlaybackContext();
    if (voiceActiveRef.current && wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      stopVoice(false);
      return;
    }
    startVoice("wake");
  }, [ensurePlaybackContext, startVoice, stopVoice]);

  const toggleVoice = useCallback(() => {
    ensurePlaybackContext();
    if (
      !voiceActiveRef.current ||
      !wsRef.current ||
      wsRef.current.readyState !== WebSocket.OPEN ||
      voiceStateRef.current === "idle"
    ) {
      startVoice("active");
      return;
    }

    if (voiceStateRef.current === "wake_listening") {
      wsRef.current.send(JSON.stringify({ type: "activate" }));
      return;
    }

    flushPlayback();
    setLiveTranscript("");
    voiceStateRef.current = "wake_listening";
    setVoiceState("wake_listening");
    wsRef.current.send(JSON.stringify({ type: "cancel_to_wake" }));
  }, [ensurePlaybackContext, flushPlayback, startVoice]);

  return {
    voiceActive,
    voiceState,
    voiceError,
    liveTranscript,
    toggleRecognition,
    toggleVoice,
  };
}
