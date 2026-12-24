const form = document.getElementById("ask");
const reply = document.getElementById("reply");

function add(tag, text, parent = reply) {
  const node = parent.appendChild(document.createElement(tag));
  node.textContent = text;
  return node;
}

let finished = false; // an answer, limit or error event arrived

function show(event) {
  if (event.event !== "search") finished = true;
  if (event.event === "search") {
    add("p", `Searched "${event.query}": ${event.found.length} passages`).title = event.found.join("\n");
  } else if (event.event === "answer") {
    add("pre", event.text);
    if (event.closest) {
      const line = add("p", "Closest page found, not an answer: ");
      add("a", event.closest.source, line).href = event.closest.url;
      add("p", `Docs at commit ${event.commit}.`);
    } else {
      add("p", `Sources: ${event.sources.join("; ") || "none cited"}. Docs at commit ${event.commit}.`);
    }
  } else {
    add("p", event.message).className = "state";
  }
}

form.addEventListener("submit", async (submitted) => {
  submitted.preventDefault();
  const button = form.querySelector("button");
  button.disabled = true;
  reply.replaceChildren();
  finished = false;
  const waiting = add("p", "Searching and reading. This can take a minute.");
  waiting.className = "waiting";
  try {
    const response = await fetch("/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: form.querySelector("textarea").value }),
    });
    if (!response.ok) throw new Error(`the server answered ${response.status}`);
    const lines = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    for (let part = await lines.read(); !part.done; part = await lines.read()) {
      const complete = (buffer + part.value).split("\n");
      buffer = complete.pop();
      complete.forEach((line) => show(JSON.parse(line)));
      reply.appendChild(waiting);
    }
    if (!finished) throw new Error("the search stopped before an answer");
  } catch (error) {
    add("p", `Could not get an answer: ${error.message}. See the terminal running hindcast serve.`).className = "state";
  }
  waiting.remove();
  button.disabled = false;
});
