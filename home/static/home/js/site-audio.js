(function () {
  "use strict";

  const audio = document.querySelector("[data-site-audio]");
  if (!audio) return;

  const STORAGE_KEY = "mesa-samba";
  const VOLUME = 0.42;

  const tracks = readTracks();
  const signature = tracks.map(function (track) {
    return track.src;
  }).join("\n");

  let intent = "play";
  let sequence = true;
  let index = 0;
  let rememberTime = 0;
  let positionReady = false;
  let unlockHandler = null;
  let heldByTab = false;
  let heldByVideo = false;
  let errorSkips = 0;

  const stored = readStored();
  intent = resolveIntent(stored);
  if (stored && stored.sequence === false) sequence = false;
  if (stored && stored.signature === signature && tracks.length) {
    if (Number.isInteger(stored.index) && stored.index >= 0 && stored.index < tracks.length) {
      index = stored.index;
    }
    if (typeof stored.time === "number" && isFinite(stored.time) && stored.time > 0) {
      rememberTime = stored.time;
    }
  }

  audio.volume = VOLUME;
  syncLoop();

  function readTracks() {
    const node = document.getElementById("site-audio-faixas");
    if (!node) return [];
    try {
      const data = JSON.parse(node.textContent || "[]");
      if (!Array.isArray(data)) return [];
      return data.filter(function (item) {
        return item && typeof item.src === "string" && item.src;
      });
    } catch (_) {
      return [];
    }
  }

  function readStored() {
    try {
      const raw = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || "null");
      return raw && typeof raw === "object" ? raw : null;
    } catch (_) {
      return null;
    }
  }

  function resolveIntent(state) {
    if (!state) return "play";
    if (state.intent === "pause" || state.intent === "play") return state.intent;
    if (state.wantPlay === false) return "pause";
    return "play";
  }

  function wrap(value) {
    const total = tracks.length;
    if (!total) return 0;
    return ((value % total) + total) % total;
  }

  function persist() {
    if (!tracks.length) return;
    const time = positionReady ? audio.currentTime || 0 : rememberTime;
    try {
      sessionStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          intent: intent,
          sequence: sequence,
          index: index,
          time: time,
          signature: signature,
        })
      );
    } catch (_) {}
  }

  function clearUnlock() {
    if (!unlockHandler) return;
    window.removeEventListener("pointerdown", unlockHandler, true);
    unlockHandler = null;
  }

  function bindUnlock() {
    if (unlockHandler || intent !== "play") return;
    unlockHandler = function (event) {
      const target = event.target;
      if (target && target.closest && target.closest("[data-site-audio-controls]")) {
        return;
      }
      clearUnlock();
      if (intent !== "play") return;
      startPlayback();
    };
    window.addEventListener("pointerdown", unlockHandler, true);
  }

  function syncLoop() {
    audio.loop = !sequence || tracks.length < 2;
  }

  function panelEls() {
    return {
      panel: document.querySelector("[data-site-audio-panel]"),
      listBtn: document.querySelector("[data-site-audio-list]"),
    };
  }

  function closeNavMenu() {
    const links = document.querySelector(".nav-links");
    const toggle = document.querySelector(".nav-toggle");
    if (links) links.classList.remove("open");
    if (toggle) toggle.setAttribute("aria-expanded", "false");
  }

  function closePanel(restoreFocus) {
    const els = panelEls();
    if (!els.panel || els.panel.hidden) return;
    els.panel.hidden = true;
    if (els.listBtn) {
      els.listBtn.setAttribute("aria-expanded", "false");
      if (restoreFocus) els.listBtn.focus();
    }
  }

  function openPanel() {
    const els = panelEls();
    if (!els.panel) return;
    closeNavMenu();
    els.panel.hidden = false;
    if (els.listBtn) els.listBtn.setAttribute("aria-expanded", "true");
    const current = els.panel.querySelector("[data-site-audio-track].is-current");
    if (current) current.focus();
  }

  function updateChrome() {
    const controls = document.querySelector("[data-site-audio-controls]");
    const toggle = document.querySelector("[data-site-audio-toggle]");
    const title = document.querySelector("[data-site-audio-title]");
    const track = tracks[index];
    const playing = intent === "play" && !audio.paused;
    if (controls) controls.classList.toggle("is-single", tracks.length < 2);
    if (title) {
      title.textContent = track && track.titulo ? track.titulo : "";
      title.hidden = !track || !track.titulo;
    }
    const sequenceBtn = document.querySelector("[data-site-audio-sequence]");
    const note = document.querySelector("[data-site-audio-note]");
    if (sequenceBtn) sequenceBtn.setAttribute("aria-pressed", sequence ? "true" : "false");
    if (note) {
      note.textContent = sequence
        ? "No fim de cada música, toca a próxima."
        : "Repete a música escolhida.";
    }
    document.querySelectorAll("[data-site-audio-track]").forEach(function (btn) {
      const current = Number(btn.getAttribute("data-site-audio-track")) === index;
      btn.classList.toggle("is-current", current);
      btn.classList.toggle("is-playing", current && playing);
      if (current) btn.setAttribute("aria-current", "true");
      else btn.removeAttribute("aria-current");
    });
    if (!toggle) return;
    toggle.classList.toggle("is-playing", playing);
    toggle.setAttribute("aria-pressed", playing ? "true" : "false");
    const nome = track && track.titulo ? ": " + track.titulo : "";
    toggle.setAttribute("aria-label", (playing ? "Pausar música" : "Tocar música") + nome);
    const listBtn = document.querySelector("[data-site-audio-list]");
    if (listBtn) {
      listBtn.setAttribute("aria-label", "Lista de músicas" + nome);
    }
  }

  function applySeek() {
    try {
      if (
        rememberTime > 0.35 &&
        isFinite(audio.duration) &&
        rememberTime < audio.duration - 0.2
      ) {
        audio.currentTime = rememberTime;
      }
    } catch (_) {}
    positionReady = true;
  }

  function cue(src, seek) {
    rememberTime = seek || 0;
    positionReady = false;
    if (audio.getAttribute("src") !== src) {
      audio.src = src;
    }
    if (audio.readyState >= 1) applySeek();
  }

  function startPlayback() {
    if (!tracks.length) return;
    intent = "play";
    heldByTab = false;
    audio.volume = VOLUME;
    persist();
    const pending = audio.play();
    if (pending && typeof pending.then === "function") {
      pending
        .then(function () {
          if (intent !== "play") {
            audio.pause();
            return;
          }
          errorSkips = 0;
          updateChrome();
        })
        .catch(function () {
          if (intent === "play") bindUnlock();
          updateChrome();
        });
    }
    updateChrome();
  }

  function pauseForUser() {
    intent = "pause";
    heldByTab = false;
    heldByVideo = false;
    clearUnlock();
    persist();
    audio.pause();
    updateChrome();
  }

  function loadTrack(nextIndex, seek, shouldPlay) {
    if (!tracks.length) return;
    index = wrap(nextIndex);
    cue(tracks[index].src, seek);
    syncLoop();
    persist();
    updateChrome();
    if (shouldPlay && intent === "play") {
      startPlayback();
      return;
    }
    if (intent !== "play") {
      audio.pause();
      updateChrome();
    }
  }

  audio.addEventListener("loadedmetadata", applySeek);
  audio.addEventListener("play", function () {
    if (intent !== "play") {
      audio.pause();
      return;
    }
    updateChrome();
  });
  audio.addEventListener("pause", updateChrome);
  audio.addEventListener("ended", function () {
    if (!sequence || audio.loop || intent !== "play" || tracks.length < 2) return;
    errorSkips = 0;
    loadTrack(index + 1, 0, true);
  });
  audio.addEventListener("error", function () {
    if (!sequence || tracks.length < 2 || intent !== "play") return;
    errorSkips += 1;
    if (errorSkips >= tracks.length) return;
    loadTrack(index + 1, 0, true);
  });

  let lastPersist = 0;
  audio.addEventListener("timeupdate", function () {
    if (!positionReady) return;
    const now = Date.now();
    if (now - lastPersist < 800) return;
    lastPersist = now;
    persist();
  });

  window.addEventListener("pagehide", persist);
  window.addEventListener("beforeunload", persist);

  document.addEventListener("click", function (event) {
    const target = event.target;
    if (!target || !target.closest) return;
    const listBtn = target.closest("[data-site-audio-list]");
    const trackBtn = target.closest("[data-site-audio-track]");
    const sequenceBtn = target.closest("[data-site-audio-sequence]");
    const prev = target.closest("[data-site-audio-prev]");
    const next = target.closest("[data-site-audio-next]");
    const toggle = target.closest("[data-site-audio-toggle]");
    const inControls = target.closest("[data-site-audio-controls]");
    if (!inControls) {
      closePanel(false);
      return;
    }
    if (listBtn) {
      event.preventDefault();
      if (panelEls().panel && panelEls().panel.hidden) openPanel();
      else closePanel(false);
      return;
    }
    if (sequenceBtn) {
      event.preventDefault();
      sequence = !sequence;
      syncLoop();
      persist();
      updateChrome();
      return;
    }
    if (trackBtn) {
      event.preventDefault();
      const picked = Number(trackBtn.getAttribute("data-site-audio-track"));
      if (!Number.isInteger(picked)) return;
      intent = "play";
      loadTrack(picked, 0, true);
      closePanel(false);
      return;
    }
    if (!prev && !next && !toggle) return;
    event.preventDefault();
    if (prev) {
      loadTrack(index - 1, 0, intent === "play");
      return;
    }
    if (next) {
      loadTrack(index + 1, 0, intent === "play");
      return;
    }
    if (intent === "play" && !audio.paused) pauseForUser();
    else startPlayback();
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    const panel = panelEls().panel;
    if (!panel || panel.hidden) return;
    if (document.querySelector("dialog[open]")) return;
    event.preventDefault();
    closePanel(true);
  });

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) {
      persist();
      if (intent === "play" && !audio.paused) {
        heldByTab = true;
        audio.pause();
      }
      return;
    }
    if (!heldByTab) return;
    heldByTab = false;
    if (intent === "play") startPlayback();
  });

  window.addEventListener("pageshow", function (event) {
    if (!event.persisted) return;
    intent = resolveIntent(readStored());
    if (intent !== "play") {
      clearUnlock();
      heldByTab = false;
      heldByVideo = false;
      audio.pause();
      updateChrome();
    }
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", updateChrome);
  } else {
    updateChrome();
  }

  window.MesaAudio = {
    pauseTemporary: function () {
      if (intent !== "play" || audio.paused) return;
      heldByVideo = true;
      audio.pause();
    },
    resumeTemporary: function () {
      if (!heldByVideo) return;
      heldByVideo = false;
      if (intent === "play") startPlayback();
    },
  };

  if (!tracks.length) return;

  loadTrack(index, rememberTime, false);
  if (intent === "play") startPlayback();
  else {
    clearUnlock();
    audio.pause();
    updateChrome();
  }
})();
