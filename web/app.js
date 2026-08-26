(function() {
  // DOM Elements
  const statusDot = document.getElementById('status-dot');
  const connStatus = document.getElementById('connection-status');
  const bgBlur = document.getElementById('bg-blur');
  const trackCover = document.getElementById('track-cover');
  const trackTitle = document.getElementById('track-title');
  const trackArtist = document.getElementById('track-artist');
  const trackAlbum = document.getElementById('track-album');
  const playbackBadge = document.getElementById('playback-badge');
  const playbackText = document.getElementById('playback-text');
  const timeCurrent = document.getElementById('time-current');
  const timeDuration = document.getElementById('time-duration');
  const progressBarFill = document.getElementById('progress-bar-fill');
  const lyricsList = document.getElementById('lyrics-list');
  const lyricsScrollWrapper = document.getElementById('lyrics-scroll-wrapper');
  
  // OBS Widget Elements
  const obsCover = document.getElementById('obs-cover');
  const obsTrackInfo = document.getElementById('obs-track-info');
  const obsCurrentLyric = document.getElementById('obs-current-lyric');
  const obsTransLyric = document.getElementById('obs-trans-lyric');

  // Buttons & Controls
  const btnObsMode = document.getElementById('btn-obs-mode');
  const btnSettings = document.getElementById('btn-settings');
  const btnFullscreen = document.getElementById('btn-fullscreen');
  const settingsModal = document.getElementById('settings-modal');
  const modalClose = document.getElementById('modal-close');
  const btnSaveSettings = document.getElementById('btn-save-settings');
  const settingFontSize = document.getElementById('setting-font-size');
  const valFontSize = document.getElementById('val-font-size');
  const settingShowTrans = document.getElementById('setting-show-trans');
  const settingAlign = document.getElementById('setting-align');

  const offsetMinus = document.getElementById('offset-minus');
  const offsetPlus = document.getElementById('offset-plus');
  const offsetReset = document.getElementById('offset-reset');
  const offsetValue = document.getElementById('offset-value');

  // State
  let ws = null;
  let currentLyrics = [];
  let currentActiveIndex = -2;
  let currentOffsetMs = 0;
  let currentTrackId = null;
  let currentTrackTitle = "";
  let isObsMode = false;

  // Settings
  let settings = {
    fontSize: 28,
    showTrans: true,
    align: 'left'
  };

  // Format Milliseconds to MM:SS
  function formatTime(ms) {
    if (!ms || ms < 0) return "00:00";
    const totalSecs = Math.floor(ms / 1000);
    const mins = Math.floor(totalSecs / 60);
    const secs = totalSecs % 60;
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  }

  // Load Settings from LocalStorage
  function loadSettings() {
    try {
      const saved = localStorage.getItem('ncm_lyrics_settings');
      if (saved) {
        settings = Object.assign(settings, JSON.parse(saved));
      }
    } catch (e) {}

    // Apply URL params
    const params = new URLSearchParams(window.location.search);
    if (params.has('obs')) {
      setObsMode(params.get('obs') === '1' || params.get('obs') === 'true');
    }

    applySettings();
  }

  function applySettings() {
    document.documentElement.style.setProperty('--lyric-size', `${settings.fontSize}px`);
    document.documentElement.style.setProperty('--lyric-align', settings.align);
    
    if (settingFontSize) {
      settingFontSize.value = settings.fontSize;
      valFontSize.innerText = `${settings.fontSize}px`;
    }
    if (settingShowTrans) settingShowTrans.checked = settings.showTrans;
    if (settingAlign) settingAlign.value = settings.align;

    // Toggle translation visibility
    const transElements = document.querySelectorAll('.lyric-sub');
    transElements.forEach(el => {
      el.style.display = settings.showTrans ? 'block' : 'none';
    });
  }

  function saveSettings() {
    settings.fontSize = parseInt(settingFontSize.value, 10);
    settings.showTrans = settingShowTrans.checked;
    settings.align = settingAlign.value;

    try {
      localStorage.setItem('ncm_lyrics_settings', JSON.stringify(settings));
    } catch (e) {}

    applySettings();
  }

  function setObsMode(enable) {
    isObsMode = enable;
    if (isObsMode) {
      document.body.classList.add('obs-mode');
    } else {
      document.body.classList.remove('obs-mode');
    }
  }

  const progressBarBg = document.getElementById('progress-bar-bg');
  const seekMinus = document.getElementById('seek-minus');
  const seekPlus = document.getElementById('seek-plus');
  const seekZero = document.getElementById('seek-zero');

  let currentDurationMs = 0;

  // Render Full Lyrics List
  function renderLyrics(lines) {
    currentLyrics = lines || [];
    lyricsList.innerHTML = '';
    currentActiveIndex = -2;

    if (!currentLyrics || currentLyrics.length === 0) {
      lyricsList.innerHTML = `
        <div class="lyric-item lyric-empty">
          <p class="lyric-main">暂无歌词或纯音乐</p>
          <p class="lyric-sub">当前播放歌曲未获取到歌词内容</p>
        </div>
      `;
      return;
    }

    const fragment = document.createDocumentFragment();
    currentLyrics.forEach((line, index) => {
      const item = document.createElement('div');
      item.className = 'lyric-item';
      item.dataset.index = index;
      item.dataset.time = line.time_ms;
      item.title = `点击跳转至 ${formatTime(line.time_ms)}`;

      // Click lyric line to seek directly
      item.addEventListener('click', () => {
        sendSeek(line.time_ms);
      });

      const mainText = document.createElement('p');
      mainText.className = 'lyric-main';
      mainText.innerText = line.text || '♪';

      item.appendChild(mainText);

      if (line.translation) {
        const subText = document.createElement('p');
        subText.className = 'lyric-sub';
        subText.innerText = line.translation;
        if (!settings.showTrans) {
          subText.style.display = 'none';
        }
        item.appendChild(subText);
      }

      fragment.appendChild(item);
    });

    lyricsList.appendChild(fragment);
  }

  // Update Active Lyric Line & Smooth Scroll
  function updateActiveLyric(index, currentLine) {
    if (index === currentActiveIndex) return;
    currentActiveIndex = index;

    // Remove active from all
    const allItems = lyricsList.querySelectorAll('.lyric-item');
    allItems.forEach(el => el.classList.remove('active'));

    if (index >= 0 && index < allItems.length) {
      const activeEl = allItems[index];
      activeEl.classList.add('active');

      // Smooth scroll active element to middle
      const wrapperRect = lyricsScrollWrapper.getBoundingClientRect();
      const elRect = activeEl.getBoundingClientRect();
      const scrollTop = lyricsScrollWrapper.scrollTop;
      const targetScroll = scrollTop + (elRect.top - wrapperRect.top) - (wrapperRect.height / 2) + (elRect.height / 2);

      lyricsScrollWrapper.scrollTo({
        top: Math.max(0, targetScroll),
        behavior: 'smooth'
      });
    }

    // Update OBS Overlay
    if (currentLine) {
      obsCurrentLyric.innerText = currentLine.text || '';
      obsTransLyric.innerText = (settings.showTrans && currentLine.translation) ? currentLine.translation : '';
    } else if (index === -1) {
      obsCurrentLyric.innerText = '♪ 前奏 ♪';
      obsTransLyric.innerText = '';
    }
  }

  // Update Track Information & Media State
  function updateTrackInfo(track, status) {
    if (!track) return;

    if (track.title !== currentTrackTitle || (track.id && track.id !== currentTrackId)) {
      currentTrackTitle = track.title;
      currentTrackId = track.id;

      trackTitle.innerText = track.title || '未知歌曲';
      trackArtist.innerText = track.artist || '未知歌手';
      trackAlbum.innerText = track.album ? `专辑: ${track.album}` : '';

      obsTrackInfo.innerText = `${track.title || ''} - ${track.artist || ''}`;

      const coverUrl = track.cover_url || 'https://p2.music.126.net/6y-UleORITEDbvrOLV0Q8A==/5639395138885805.jpg';
      trackCover.src = coverUrl;
      obsCover.src = coverUrl;
      bgBlur.style.backgroundImage = `url('${coverUrl}')`;
    }

    // Status Badge
    if (status === 'playing') {
      playbackBadge.style.display = 'flex';
      playbackText.innerText = '播放中';
    } else if (status === 'paused') {
      playbackBadge.style.display = 'flex';
      playbackText.innerText = '已暂停';
    } else {
      playbackBadge.style.display = 'none';
    }
  }

  // Handle Tick Packet
  function handleTick(data) {
    const status = data.status;
    const track = data.track;
    const pos = data.position_ms || 0;
    const dur = data.duration_ms || (track ? track.duration_ms : 0) || 0;
    currentDurationMs = dur;
    const progress = data.progress || (dur > 0 ? pos / dur : 0);
    const currentLine = data.current_line;
    const lineIndex = currentLine ? currentLine.index : (data.is_prelude ? -1 : -2);

    currentOffsetMs = data.offset_ms || 0;
    offsetValue.innerText = `${currentOffsetMs >= 0 ? '+' : ''}${currentOffsetMs}ms`;

    updateTrackInfo(track, status);

    timeCurrent.innerText = formatTime(pos);
    timeDuration.innerText = formatTime(dur);
    progressBarFill.style.width = `${Math.min(100, progress * 100)}%`;

    updateActiveLyric(lineIndex, currentLine);
  }

  // WebSocket Connection
  function connectWebSocket() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws`;

    connStatus.innerText = '正在连接...';
    statusDot.classList.add('disconnected');

    ws = new WebSocket(wsUrl);

    ws.onopen = function() {
      connStatus.innerText = '已连接推送';
      statusDot.classList.remove('disconnected');
      console.log('[WS] Connected to NCM Lyrics Server');
    };

    ws.onmessage = function(event) {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === 'init') {
          if (msg.lyrics && msg.lyrics.lines) {
            renderLyrics(msg.lyrics.lines);
          }
          if (msg.state) {
            handleTick(msg.state);
          }
        } else if (msg.type === 'track_change') {
          // Song changed, request fresh lyrics or wait for init
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ action: 'get_lyrics' }));
          }
        } else if (msg.type === 'lyrics_data') {
          if (msg.data && msg.data.lines) {
            renderLyrics(msg.data.lines);
          }
        } else if (msg.type === 'tick') {
          handleTick(msg);
        }
      } catch (e) {
        console.error('[WS] Parse message error:', e);
      }
    };

    ws.onclose = function() {
      connStatus.innerText = '连接断开，重连中...';
      statusDot.classList.add('disconnected');
      setTimeout(connectWebSocket, 2000);
    };

    ws.onerror = function() {
      ws.close();
    };
  }

  // Adjust Offset via WebSocket / API
  function sendOffset(delta) {
    const targetOffset = delta === 0 ? 0 : currentOffsetMs + delta;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action: 'set_offset', offset_ms: targetOffset }));
    } else {
      fetch('/api/offset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ offset_ms: targetOffset })
      });
    }
  }

  // Send Seek via WebSocket / API
  function sendSeek(positionMs) {
    const targetPos = Math.max(0, positionMs);
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action: 'seek', position_ms: targetPos }));
    } else {
      fetch('/api/seek', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ position_ms: targetPos })
      });
    }
  }

  function sendSeekDelta(deltaMs) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action: 'seek_delta', delta_ms: deltaMs }));
    } else {
      fetch('/api/seek', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ delta_ms: deltaMs })
      });
    }
  }

  // Progress Bar Click Seek
  if (progressBarBg) {
    progressBarBg.addEventListener('click', (e) => {
      if (currentDurationMs <= 0) return;
      const rect = progressBarBg.getBoundingClientRect();
      const clickX = e.clientX - rect.left;
      const ratio = Math.max(0, Math.min(1, clickX / rect.width));
      const targetPos = Math.floor(ratio * currentDurationMs);
      sendSeek(targetPos);
    });
  }

  // Seek Buttons
  if (seekMinus) seekMinus.addEventListener('click', () => sendSeekDelta(-5000));
  if (seekPlus) seekPlus.addEventListener('click', () => sendSeekDelta(5000));
  if (seekZero) seekZero.addEventListener('click', () => sendSeek(0));

  // Offset Buttons
  offsetMinus.addEventListener('click', () => sendOffset(-100));
  offsetPlus.addEventListener('click', () => sendOffset(100));
  offsetReset.addEventListener('click', () => sendOffset(0));

  // Keyboard Shortcuts
  window.addEventListener('keydown', (e) => {
    // Ignore when typing inside input / modal
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;

    if (e.key === 'ArrowLeft') {
      e.preventDefault();
      sendSeekDelta(-3000);
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      sendSeekDelta(3000);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      sendOffset(-100);
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      sendOffset(100);
    } else if (e.key.toLowerCase() === 'r') {
      sendSeek(0);
    }
  });

  btnObsMode.addEventListener('click', () => {
    setObsMode(!isObsMode);
  });

  btnFullscreen.addEventListener('click', () => {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen().catch(() => {});
    } else {
      document.exitFullscreen().catch(() => {});
    }
  });

  btnSettings.addEventListener('click', () => {
    settingsModal.style.display = 'flex';
  });

  modalClose.addEventListener('click', () => {
    settingsModal.style.display = 'none';
  });

  btnSaveSettings.addEventListener('click', () => {
    saveSettings();
    settingsModal.style.display = 'none';
  });

  settingFontSize.addEventListener('input', (e) => {
    valFontSize.innerText = `${e.target.value}px`;
    document.documentElement.style.setProperty('--lyric-size', `${e.target.value}px`);
  });

  // Init
  loadSettings();
  connectWebSocket();
})();
