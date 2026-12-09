let lastBulkPrevious = null;

function readFiltersFromUrl() {
  const sp = new URLSearchParams(window.location.search);
  return {
    status: sp.get("status") || "",
    priority: sp.get("priority") || "",
    assignee: sp.get("assignee") || "",
    q: sp.get("q") || "",
  };
}

function writeFiltersToUrl(f) {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) {
    if (v) sp.set(k, v);
  }
  const qs = sp.toString();
  window.history.replaceState(null, "", qs ? `?${qs}` : window.location.pathname);
}

function getFormFilters() {
  return {
    status: document.getElementById("filter-status").value,
    priority: document.getElementById("filter-priority").value,
    assignee: document.getElementById("filter-assignee").value.trim(),
    q: document.getElementById("filter-q").value.trim(),
  };
}

function setFormFilters(f) {
  document.getElementById("filter-status").value = f.status || "";
  document.getElementById("filter-priority").value = f.priority || "";
  document.getElementById("filter-assignee").value = f.assignee || "";
  document.getElementById("filter-q").value = f.q || "";
}

async function loadTasks() {
  const f = getFormFilters();
  writeFiltersToUrl(f);
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) if (v) sp.set(k, v);
  const res = await fetch(`/api/tasks?${sp.toString()}`);
  const data = await res.json();
  const list = document.getElementById("task-list");
  list.innerHTML = "";
  for (const t of data.tasks) {
    const li = document.createElement("li");
    li.innerHTML = `<label><input type="checkbox" class="task-sel" value="${t.id}"> #${t.id} [${t.status}] (${t.priority}) ${t.title} - ${t.assignee}</label>`;
    list.appendChild(li);
  }
}

async function loadViews() {
  const res = await fetch("/api/views");
  const data = await res.json();
  const ul = document.getElementById("view-list");
  ul.innerHTML = "";
  for (const v of data.views) {
    const li = document.createElement("li");
    const applyBtn = document.createElement("button");
    applyBtn.textContent = v.name;
    applyBtn.onclick = () => { setFormFilters(v.filters || {}); loadTasks(); };
    const delBtn = document.createElement("button");
    delBtn.textContent = "Delete";
    delBtn.onclick = async () => { await fetch(`/api/views/${v.id}`, { method: "DELETE" }); loadViews(); };
    li.append(applyBtn, delBtn);
    ul.appendChild(li);
  }
}

document.getElementById("save-view-btn").onclick = async () => {
  const name = window.prompt("View name:");
  if (!name) return;
  await fetch("/api/views", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, filters: getFormFilters() }),
  });
  loadViews();
};

document.getElementById("bulk-apply-btn").onclick = async () => {
  const ids = [...document.querySelectorAll(".task-sel:checked")].map((el) => Number(el.value));
  const status = document.getElementById("bulk-status").value;
  if (ids.length === 0) return;
  const res = await fetch("/api/tasks/bulk-status", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids, status }),
  });
  if (res.ok) {
    const data = await res.json();
    lastBulkPrevious = data.previous;
    document.getElementById("bulk-undo-btn").disabled = false;
    loadTasks();
  }
};

document.getElementById("bulk-undo-btn").onclick = async () => {
  if (!lastBulkPrevious) return;
  const byStatus = new Map();
  for (const item of lastBulkPrevious) {
    if (!byStatus.has(item.status)) byStatus.set(item.status, []);
    byStatus.get(item.status).push(item.id);
  }
  for (const [status, ids] of byStatus.entries()) {
    await fetch("/api/tasks/bulk-status", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids, status }),
    });
  }
  lastBulkPrevious = null;
  document.getElementById("bulk-undo-btn").disabled = true;
  loadTasks();
};

for (const id of ["filter-status", "filter-priority", "filter-assignee", "filter-q"]) {
  document.getElementById(id).addEventListener("change", loadTasks);
}

setFormFilters(readFiltersFromUrl());
loadTasks();
loadViews();
