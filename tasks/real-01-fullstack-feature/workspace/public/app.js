async function loadTasks() {
  const res = await fetch("/api/tasks");
  const data = await res.json();
  const list = document.getElementById("task-list");
  list.innerHTML = "";
  for (const t of data.tasks) {
    const li = document.createElement("li");
    li.textContent = `#${t.id} [${t.status}] (${t.priority}) ${t.title} - ${t.assignee}`;
    list.appendChild(li);
  }
}
loadTasks();
