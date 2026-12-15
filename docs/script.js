(() => {
  "use strict";

  const CATALOG_URL = "./tracks.json";

  const audioPlayer = document.getElementById("audio-player");
  const trackTitleEl = document.getElementById("track-title");
  const statusEl = document.getElementById("player-status");
  const timeDisplayEl = document.getElementById("time-display");
  const errorBannerEl = document.getElementById("error-banner");
  const playlistEl = document.getElementById("playlist");
  const trackCountEl = document.getElementById("track-count");
  const emptyStateEl = document.getElementById("empty-state");

  let tracks = [];
  let activeIndex = -1;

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

  function updatePlaylistUI() {
    const buttons = playlistEl.querySelectorAll(".playlist-item-btn");
    buttons.forEach((button, index) => {
      const isActive = index === activeIndex;
      button.classList.toggle("is-active", isActive);
      button.setAttribute("aria-current", isActive ? "true" : "false");
      const stateLabel = button.querySelector(".playlist-state");
      if (stateLabel) {
        if (!isActive) {
          stateLabel.textContent = "";
        } else if (audioPlayer.error) {
          stateLabel.textContent = "Error";
        } else if (!audioPlayer.paused) {
          stateLabel.textContent = "Playing";
        } else {
          stateLabel.textContent = "Selected";
        }
      }
    });
  }

  function selectTrack(index, shouldPlay) {
    if (index < 0 || index >= tracks.length) {
      return;
    }

    const track = tracks[index];
    activeIndex = index;
    clearError();
    trackTitleEl.textContent = track.title;
    setStatus("Loading...", "is-loading");
    timeDisplayEl.textContent = "0:00 / 0:00";

    audioPlayer.src = track.file;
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

  function renderPlaylist() {
    playlistEl.innerHTML = "";
    trackCountEl.textContent =
      tracks.length === 1 ? "1 track" : `${tracks.length} tracks`;

    if (tracks.length === 0) {
      emptyStateEl.hidden = false;
      trackTitleEl.textContent = "No previews available";
      setStatus("Empty", "");
      return;
    }

    emptyStateEl.hidden = true;

    tracks.forEach((track, index) => {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "playlist-item-btn";
      button.addEventListener("click", () => {
        if (index === activeIndex && !audioPlayer.paused) {
          audioPlayer.pause();
        } else if (index === activeIndex && audioPlayer.src && !audioPlayer.error) {
          audioPlayer.play().catch(() => {});
        } else {
          selectTrack(index, true);
        }
      });

      const mainSpan = document.createElement("span");
      mainSpan.className = "playlist-item-main";

      const indexSpan = document.createElement("span");
      indexSpan.className = "playlist-index";
      indexSpan.textContent = `${index + 1}.`;

      const nameSpan = document.createElement("span");
      nameSpan.className = "playlist-name";
      nameSpan.textContent = track.title;

      const stateSpan = document.createElement("span");
      stateSpan.className = "playlist-state";

      mainSpan.append(indexSpan, nameSpan);
      button.append(mainSpan, stateSpan);
      item.append(button);
      playlistEl.append(item);
    });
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
    setStatus("Error", "is-error");
    showError(
      `Unable to load or play "${title}". Please choose another track from the playlist.`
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
        selectTrack(0, false);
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
