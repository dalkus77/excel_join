(() => {
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("fileInput");
  const fileList = document.getElementById("fileList");
  const analyzeBtn = document.getElementById("analyzeBtn");
  const joinBtn = document.getElementById("joinBtn");
  const uploadStatus = document.getElementById("uploadStatus");
  const joinStatus = document.getElementById("joinStatus");
  const columnsWrap = document.getElementById("columnsWrap");
  const joinTypeEl = document.getElementById("joinType");
  const progressBar = document.getElementById("progressBar");
  const progressText = document.getElementById("progressText");
  const progressMsg = document.getElementById("progressMsg");

  let selectedFiles = [];
  let sessionId = null;
  let commonColumns = [];
  let currentEventSource = null;

  function setProgress(pct, msg) {
    const clamped = Math.max(0, Math.min(100, Math.floor(pct)));
    progressBar.style.width = `${clamped}%`;
    progressText.textContent = `${clamped}%`;
    progressMsg.textContent = msg || "";
  }

  function updateJoinButtonState() {
    const picked = getSelectedJoinColumns();
    joinBtn.disabled = !(sessionId && picked.length > 0);
  }

  function resetAfterFilesChange() {
    sessionId = null;
    commonColumns = [];
    analyzeBtn.disabled = selectedFiles.length !== 2;
    joinBtn.disabled = true;
    uploadStatus.textContent = "";
    joinStatus.textContent = "";
    renderColumns([]);
    setProgress(0, "");
  }

  function renderFileList() {
    fileList.innerHTML = "";
    selectedFiles.forEach((f, idx) => {
      const div = document.createElement("div");
      div.className = "file-item";

      const left = document.createElement("div");
      left.className = "file-name";
      left.textContent = f.name;

      const right = document.createElement("div");
      right.className = "file-badge";
      right.textContent = `${(f.size / (1024 * 1024)).toFixed(1)} MB`;

      div.appendChild(left);
      div.appendChild(right);
      fileList.appendChild(div);
    });
  }

  function renderColumns(cols) {
    columnsWrap.innerHTML = "";
    if (!cols || cols.length === 0) {
      columnsWrap.classList.add("empty");
      const m = document.createElement("div");
      m.className = "muted";
      m.textContent = "공통 컬럼이 없거나, 아직 불러오지 않았습니다.";
      columnsWrap.appendChild(m);
      return;
    }
    columnsWrap.classList.remove("empty");

    cols.forEach((c) => {
      const row = document.createElement("label");
      row.className = "col-item";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = c;
      cb.checked = true; // 기본: 모두 선택
      cb.addEventListener("change", () => {
        updateJoinButtonState();
      });
      const span = document.createElement("span");
      span.textContent = c;
      row.appendChild(cb);
      row.appendChild(span);
      columnsWrap.appendChild(row);
    });
  }

  function getSelectedJoinColumns() {
    const inputs = columnsWrap.querySelectorAll('input[type="checkbox"]');
    const picked = [];
    inputs.forEach((i) => {
      if (i.checked) picked.push(i.value);
    });
    return picked;
  }

  function takeFiles(fileListObj) {
    const arr = Array.from(fileListObj || []);
    // Keep only first 2
    selectedFiles = arr.slice(0, 2);
    renderFileList();
    resetAfterFilesChange();
    if (arr.length > 2) {
      uploadStatus.textContent = "파일은 2개만 사용할 수 있어요. 처음 2개만 선택했습니다.";
    }
  }

  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    takeFiles(e.dataTransfer.files);
  });
  dropzone.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => takeFiles(fileInput.files));

  analyzeBtn.addEventListener("click", () => {
    if (selectedFiles.length !== 2) return;

    sessionId = null;
    commonColumns = [];
    joinBtn.disabled = true;
    uploadStatus.textContent = "업로드 중...";
    joinStatus.textContent = "";
    setProgress(0, "Uploading...");

    const form = new FormData();
    form.append("files", selectedFiles[0]);
    form.append("files", selectedFiles[1]);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload");
    xhr.upload.onprogress = (evt) => {
      if (!evt.lengthComputable) return;
      // upload progress uses 0..60%
      const pct = (evt.loaded / evt.total) * 60;
      setProgress(pct, "Uploading...");
    };
    xhr.onreadystatechange = () => {
      if (xhr.readyState !== 4) return;
      if (xhr.status >= 200 && xhr.status < 300) {
        const data = JSON.parse(xhr.responseText);
        sessionId = data.session_id;
        commonColumns = data.common_columns || [];
        renderColumns(commonColumns);
        uploadStatus.textContent = `공통 컬럼 ${commonColumns.length}개를 찾았습니다.`;
        updateJoinButtonState();
        setProgress(70, "Ready");
      } else {
        let msg = "업로드 실패";
        try {
          msg = JSON.parse(xhr.responseText).detail || msg;
        } catch (_) {}
        uploadStatus.textContent = msg;
        setProgress(0, msg);
      }
    };
    xhr.send(form);
  });

  joinBtn.addEventListener("click", async () => {
    if (!sessionId) return;
    const joinColumns = getSelectedJoinColumns();
    if (joinColumns.length === 0) {
      joinStatus.textContent = "Join 컬럼을 1개 이상 선택하세요.";
      return;
    }
    joinBtn.disabled = true;
    analyzeBtn.disabled = true;
    joinStatus.textContent = "Join 작업 시작...";
    setProgress(0, "Starting job...");

    try {
      const res = await fetch("/api/join", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          join_type: joinTypeEl.value,
          join_columns: joinColumns,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Join 요청 실패");
      }
      const { job_id } = await res.json();

      if (currentEventSource) {
        currentEventSource.close();
        currentEventSource = null;
      }

      currentEventSource = new EventSource(`/api/progress/${encodeURIComponent(job_id)}`);
      currentEventSource.onmessage = async (evt) => {
        let payload = null;
        try {
          payload = JSON.parse(evt.data);
        } catch (_) {
          return;
        }
        const pct = payload.progress ?? 0;
        const msg = payload.message ?? "";
        setProgress(pct, msg);
        joinStatus.textContent = `${payload.status} - ${msg}`;

        if (payload.status === "done") {
          currentEventSource.close();
          currentEventSource = null;
          joinStatus.textContent = "완료! 다운로드를 시작합니다...";
          await downloadResult(job_id);
          joinStatus.textContent = "다운로드 완료";
          analyzeBtn.disabled = false;
          updateJoinButtonState(); // allow re-run without refresh/re-upload
        } else if (payload.status === "error") {
          currentEventSource.close();
          currentEventSource = null;
          joinStatus.textContent = `에러: ${msg || "처리 실패"}`;
          analyzeBtn.disabled = false;
          updateJoinButtonState();
        }
      };
      currentEventSource.onerror = () => {
        // SSE can error transiently; keep UI informative
      };
    } catch (e) {
      joinStatus.textContent = e.message || String(e);
      analyzeBtn.disabled = false;
      updateJoinButtonState();
    }
  });

  function parseContentDispositionFilename(cd) {
    if (!cd) return null;
    // Prefer filename*=UTF-8''...
    const mStar = cd.match(/filename\*\s*=\s*UTF-8''([^;]+)/i);
    if (mStar && mStar[1]) {
      try {
        return decodeURIComponent(mStar[1]);
      } catch (_) {
        return mStar[1];
      }
    }
    const m = cd.match(/filename\s*=\s*"([^"]+)"/i);
    if (m && m[1]) return m[1];
    return null;
  }

  async function downloadResult(jobId) {
    setProgress(100, "Downloading...");
    const res = await fetch(`/api/result/${encodeURIComponent(jobId)}`, { method: "GET" });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "결과 다운로드 실패");
    }
    const blob = await res.blob();
    const cd = res.headers.get("content-disposition");
    const filename = parseContentDispositionFilename(cd) || "joined.xlsx";

    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  // init
  renderColumns([]);
  resetAfterFilesChange();
})();

