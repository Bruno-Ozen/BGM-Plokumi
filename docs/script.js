(() => {
  "use strict";

  const CATALOG_URL = "./tracks.json";
  const SOURCE_LABELS = {
    musescore: "MuseScore Preview",
    daw: "DAW Preview",
  };

  const audioPlayer = document.getElementById("audio-player");
  const trackTitleEl = document.getElementById("track-title");
  const sourcePillEl = document.getElementById("source-pill");
  const statusEl = document.getElementById("player-status");
  const timeDisplayEl = document.getElementById("time-display");
  const errorBannerEl = document.getElementById("error-banner");
  const playlistEl = document.getElementById("playlist");
  const trackCountEl = document.getElementById("track-count");
  const emptyStateEl = document.getElementById("empty-state");

  let tracks = [];
  let activeIndex = -1;
  let activeSource = null;

  function formatTime(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) {
      return "0:00";
    }
    const totalSeconds = Math.floor(seconds);
    const mins = Math.floor(totalSeconds / 60);
    const secs = totalSeconds % 60;
    return `${mins}:${String(secs).padStart(2, "0")}`;
  }

  function updateTimeDisplay() {
    const current = formatTime(audioPlayer.currentTime);
    const duration = formatTime(audioPlayer.duration);
    timeDisplayEl.textContent = `${current} / ${duration}`;
  }

  function setStatus(label, stateClass) {
    statusEl.textContent = label;
    statusEl.className = "status-badge";
    if (stateClass) {
      statusEl.classList.add(stateClass);
    }
  }

  function showError(message) {
    errorBannerEl.textContent = message;
    errorBannerEl.hidden = false;
  }

  function clearError() {
    errorBannerEl.textContent = "";
    errorBannerEl.hidden = true;
  }

  function createIconSvg(kind) {
    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    svg.classList.add("source-btn-icon");

    const path = document.createElementNS(svgNS, "path");
    if (kind === "musescore") {
      // Musical eighth note icon
      path.setAttribute("d", "M9 18V5l12-2v13");
      const c1 = document.createElementNS(svgNS, "circle");
      c1.setAttribute("cx", "6");
      c1.setAttribute("cy", "18");
      c1.setAttribute("r", "3");
      const c2 = document.createElementNS(svgNS, "circle");
      c2.setAttribute("cx", "18");
      c2.setAttribute("cy", "16");
      c2.setAttribute("r", "3");
      svg.append(path, c1, c2);
    } else {
      // DAW audio waveform / studio faders icon
      path.setAttribute("d", "M3 12h3l3-7 4 14 3-7h5");
      svg.append(path);
    }
    return svg;
  }

  function updateSourcePill(sourceKind) {
    if (!sourceKind) {
      sourcePillEl.hidden = true;
      sourcePillEl.textContent = "";
      sourcePillEl.className = "source-pill";
      return;
    }
    sourcePillEl.hidden = false;
    sourcePillEl.textContent = SOURCE_LABELS[sourceKind];
    sourcePillEl.className = `source-pill is-${sourceKind}`;
  }

  function updatePlaylistUI() {
    const groups = playlistEl.querySelectorAll(".track-group");
    groups.forEach((group, index) => {
      const isGroupActive = index === activeIndex;
      group.classList.toggle("is-active", isGroupActive);

      const buttons = group.querySelectorAll(".source-btn");
      buttons.forEach((button) => {
        const kind = button.dataset.source;
        const isBtnActive = isGroupActive && kind === activeSource;
        button.classList.toggle("is-active", isBtnActive);
        button.setAttribute("aria-pressed", isBtnActive ? "true" : "false");

        const badge = button.querySelector(".source-btn-badge");
        if (!badge) {
          return;
        }
        if (button.disabled) {
          badge.textContent = "Unavailable";
        } else if (!isBtnActive) {
          badge.textContent = "";
        } else if (audioPlayer.error) {
          badge.textContent = "Error";
        } else if (!audioPlayer.paused) {
          badge.textContent = "Playing";
        } else {
          badge.textContent = "Selected";
        }
      });
    });
  }

  function selectTrackSource(index, sourceKind, shouldPlay) {
    if (index < 0 || index >= tracks.length) {
      return;
    }
    const track = tracks[index];
    const sourceEntry = track.sources && track.sources[sourceKind];
    if (!sourceEntry || !sourceEntry.file) {
      return;
    }

    activeIndex = index;
    activeSource = sourceKind;
    clearError();
    trackTitleEl.textContent = track.title;
    updateSourcePill(sourceKind);
    setStatus("Loading...", "is-loading");
    timeDisplayEl.textContent = "0:00 / 0:00";

    audioPlayer.src = sourceEntry.file;
    audioPlayer.load();
    updatePlaylistUI();

    if (shouldPlay) {
      const playPromise = audioPlayer.play();
      if (playPromise && typeof playPromise.catch === "function") {
        playPromise.catch(() => {
          setStatus("Paused", "");
          updatePlaylistUI();
        });
      }
    }
  }

  function createSourceButton(track, index, sourceKind) {
    const sourceEntry = track.sources && track.sources[sourceKind];
    const isAvailable = Boolean(sourceEntry && sourceEntry.file);

    const button = document.createElement("button");
    button.type = "button";
    button.className = `source-btn source-btn--${sourceKind}`;
    button.dataset.source = sourceKind;
    button.disabled = !isAvailable;
    button.setAttribute("aria-pressed", "false");
    if (!isAvailable) {
      button.title = `${SOURCE_LABELS[sourceKind]} is not available yet`;
    }

    const icon = createIconSvg(sourceKind);
    const label = document.createElement("span");
    label.textContent = SOURCE_LABELS[sourceKind];

    const badge = document.createElement("span");
    badge.className = "source-btn-badge";
    badge.textContent = isAvailable ? "" : "Unavailable";

    button.append(icon, label, badge);

    if (isAvailable) {
      button.addEventListener("click", () => {
        const sameSelection = index === activeIndex && activeSource === sourceKind;
        if (sameSelection && !audioPlayer.paused) {
          audioPlayer.pause();
        } else if (sameSelection && audioPlayer.src && !audioPlayer.error) {
          audioPlayer.play().catch(() => {});
        } else {
          selectTrackSource(index, sourceKind, true);
        }
      });
    }

    return button;
  }

  function renderPlaylist() {
    playlistEl.innerHTML = "";
    trackCountEl.textContent =
      tracks.length === 1 ? "1 track" : `${tracks.length} tracks`;

    if (tracks.length === 0) {
      emptyStateEl.hidden = false;
      trackTitleEl.textContent = "No previews available";
      updateSourcePill(null);
      setStatus("Empty", "");
      return;
    }

    emptyStateEl.hidden = true;

    tracks.forEach((track, index) => {
      const item = document.createElement("li");
      item.className = "track-group";

      const header = document.createElement("div");
      header.className = "track-group-header";

      const indexEl = document.createElement("span");
      indexEl.className = "track-group-index";
      indexEl.textContent = `${index + 1}.`;

      const titleEl = document.createElement("h3");
      titleEl.className = "track-group-title";
      titleEl.textContent = track.title;

      header.append(indexEl, titleEl);

      const actions = document.createElement("div");
      actions.className = "source-actions";
      actions.append(
        createSourceButton(track, index, "musescore"),
        createSourceButton(track, index, "daw")
      );

      item.append(header, actions);
      playlistEl.append(item);
    });
  }

  function pickDefaultSource(track) {
    if (track.sources && track.sources.daw) {
      return "daw";
    }
    if (track.sources && track.sources.musescore) {
      return "musescore";
    }
    return null;
  }

  audioPlayer.addEventListener("loadstart", () => {
    if (activeIndex >= 0) {
      setStatus("Loading...", "is-loading");
    }
  });

  audioPlayer.addEventListener("loadedmetadata", () => {
    updateTimeDisplay();
    if (audioPlayer.paused) {
      setStatus("Ready", "");
    }
  });

  audioPlayer.addEventListener("canplay", () => {
    if (audioPlayer.paused && !audioPlayer.error) {
      setStatus("Ready", "");
    }
  });

  audioPlayer.addEventListener("playing", () => {
    clearError();
    setStatus("Playing", "is-playing");
    updatePlaylistUI();
  });

  audioPlayer.addEventListener("pause", () => {
    if (!audioPlayer.ended && !audioPlayer.error) {
      setStatus("Paused", "");
    }
    updatePlaylistUI();
  });

  audioPlayer.addEventListener("ended", () => {
    setStatus("Finished", "");
    updatePlaylistUI();
  });

  audioPlayer.addEventListener("timeupdate", updateTimeDisplay);
  audioPlayer.addEventListener("durationchange", updateTimeDisplay);

  audioPlayer.addEventListener("error", () => {
    const activeTrack = tracks[activeIndex];
    const title = activeTrack ? activeTrack.title : "Selected track";
    const sourceLabel = activeSource ? SOURCE_LABELS[activeSource] : "Audio";
    setStatus("Error", "is-error");
    showError(
      `Unable to load or play "${title}" (${sourceLabel}). Please choose another preview.`
    );
    updatePlaylistUI();
  });

  async function init() {
    try {
      const response = await fetch(CATALOG_URL, { cache: "no-store" });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const data = await response.json();
      tracks = Array.isArray(data.tracks) ? data.tracks : [];
      renderPlaylist();
      if (tracks.length > 0) {
        const defaultSource = pickDefaultSource(tracks[0]);
        if (defaultSource) {
          selectTrackSource(0, defaultSource, false);
        }
      }
    } catch (error) {
      tracks = [];
      renderPlaylist();
      setStatus("Error", "is-error");
      showError(
        `Failed to load track catalog (${error.message}). Please try refreshing the page.`
      );
    }
  }

  init();
})();
