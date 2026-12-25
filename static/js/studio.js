// CraftiPy studio client — Phase 6 minimal, fleshed out in Phase 7
document.getElementById("generate-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const formData = new FormData();
  formData.append("prompt", form.prompt.value);
  formData.append("theme_id", form.theme.value);
  for (const file of form.backend_files.files) {
    formData.append("files", file);
  }

  const res = await fetch("/api/generate", { method: "POST", body: formData });
  const reader = res.body.getReader();
  const decoder = new TextDecoder();

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    console.log(decoder.decode(value));
  }
});
