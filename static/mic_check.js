"use strict";
// Exercise the same microphone, audio context and PCM worklet as local recognition.
// Keep the samples in memory only. Do not contact /listen or the booking API.
function microphoneTest() {
  const run = $("testMic"),
    report = $("micResult"),
    meter = $("micLevel"),
    playback = $("micPlayback"),
    save = $("micReport");
  let generation = 0,
    track,
    audio,
    timer,
    source,
    recording,
    replay,
    stats;
  const stop = () => {
    generation++;
    clearTimeout(timer);
    if (track) {
      track.onended = null;
      track.stop();
      track = null;
    }
    source?.disconnect();
    source = null;
    replay?.stop();
    replay = null;
    audio?.close().catch(() => {});
    audio = null;
    run.textContent = "Test microphone";
    meter.value = 0;
  };
  const purge = () => {
    stop();
    playback.hidden = save.hidden = true;
    recording = stats = null;
  };
  const hide = () => {
    if (document.hidden) {
      purge();
      report.textContent = "Test cleared while this tab was hidden.";
    }
  };
  document.addEventListener("visibilitychange", hide);
  window.addEventListener("pagehide", purge);
  dialog.addEventListener(
    "close",
    () => {
      purge();
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", purge);
    },
    { once: true },
  );
  playback.onclick = async () => {
    if (!recording) return;
    stop();
    const id = generation;
    try {
      audio = new AudioContext();
      await audio.resume();
      if (id !== generation) return;
      replay = audio.createBufferSource();
      const buffer = audio.createBuffer(1, recording.length, 16000);
      buffer.copyToChannel(recording, 0);
      replay.buffer = buffer;
      replay.onended = () => {
        if (id === generation) stop();
      };
      replay.connect(audio.destination);
      replay.start();
    } catch {
      if (id !== generation) return;
      stop();
      report.textContent = "Playback unavailable. Check your audio output.";
    }
  };
  save.onclick = () => {
    if (stats)
      download("Relay-microphone.json", JSON.stringify(stats, null, 2), "application/json");
  };
  run.onclick = async () => {
    if (audio && !replay) {
      purge();
      report.textContent = "Test stopped.";
      return;
    }
    purge();
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      report.textContent = "Use HTTPS or localhost in a browser with microphone support.";
      return;
    }
    const id = generation;
    const fail = (msg) => {
      if (id !== generation) return;
      purge();
      report.textContent = msg;
    };
    try {
      run.textContent = "Stop test";
      report.textContent = "Allow microphone access, then speak for four seconds.";
      timer = setTimeout(() => fail("No microphone response. Check site permissions."), 20000);
      audio = new AudioContext({ sampleRate: 16000 });
      await audio.resume();
      if (id !== generation) return;
      await audio.audioWorklet.addModule("/static/pcm.js");
      if (id !== generation) return;
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
      });
      if (id !== generation || !dialog.open || document.hidden) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      track = stream.getAudioTracks()[0];
      if (!track) return fail("No microphone found.");
      track.onended = () => fail("Microphone disconnected. Reconnect it and retry.");
      clearTimeout(timer);
      timer = setTimeout(() => fail("No audio frames received. Check the input device."), 7500);
      source = audio.createMediaStreamSource(stream);
      const node = new AudioWorkletNode(audio, "pcm");
      const samples = new Float32Array(64000);
      let offset = 0,
        peak = 0,
        active = 0,
        clipping = 0;
      report.textContent = "Speak now. Your audio stays in this tab.";
      node.port.onmessage = ({ data }) => {
        if (id !== generation) return;
        const chunk = new Int16Array(data.pcm);
        for (const value of chunk) {
          const magnitude = Math.abs(value) / 32768;
          peak = Math.max(peak, magnitude);
          if (magnitude >= 0.999) clipping++;
          samples[offset++] = value / 32768;
        }
        if (data.power > 0.007) active++;
        meter.value = Math.min(1, Math.sqrt(data.power * 4));
        if (offset >= samples.length) {
          const result = active < 3 ? "quiet" : clipping > 320 ? "clipping" : "signal";
          stats = {
            checkedAt: new Date().toISOString(),
            sampleRateHz: audio.sampleRate,
            durationMs: 4000,
            frames: offset,
            peakDbFS: peak ? Math.round(20 * Math.log10(peak)) : null,
            activeMs: active * 100,
            clippedSamples: clipping,
            result,
          };
          recording = samples;
          stop();
          playback.hidden = save.hidden = false;
          report.textContent =
            (result === "quiet"
              ? "Very quiet. Check the selected input and speak closer."
              : result === "clipping"
                ? "Clipping detected. Lower the input level."
                : "Signal detected. Play it back to check clarity.") +
            " Peak " +
            (stats.peakDbFS === null ? "silent" : stats.peakDbFS + " dBFS") +
            ".";
        }
      };
      source.connect(node);
      node.connect(audio.destination);
    } catch (e) {
      fail(
        e.name === "NotAllowedError"
          ? "Microphone permission denied. Allow access in site settings."
          : e.name === "NotFoundError"
            ? "No microphone found. Connect a device and retry."
            : "Could not open the microphone. Close other audio apps or try another browser.",
      );
    }
  };
}
