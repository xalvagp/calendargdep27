(function () {
  "use strict";

  function formatSize(bytes) {
    if (bytes >= 1024 * 1024 * 1024) return (bytes / 1024 / 1024 / 1024).toFixed(1) + " GB";
    if (bytes >= 1024 * 1024) return (bytes / 1024 / 1024).toFixed(1) + " MB";
    if (bytes >= 1024) return Math.round(bytes / 1024) + " KB";
    return bytes + " B";
  }

  function describe(files) {
    if (!files || !files.length) return "";
    var total = 0;
    for (var i = 0; i < files.length; i += 1) total += files[i].size;
    if (files.length === 1) return files[0].name + " · " + formatSize(files[0].size);
    return files.length + " fotos · " + formatSize(total);
  }

  document.querySelectorAll("[data-dropzone]").forEach(function (zone) {
    var form = zone.closest("form");
    var input = form ? form.querySelector('input[type="file"]') : null;
    var summary = form ? form.querySelector("[data-file-summary]") : null;

    function refresh() {
      if (!summary || !input) return;
      var text = describe(input.files);
      summary.textContent = text;
      summary.hidden = !text;
    }

    if (input) input.addEventListener("change", refresh);
    if (summary) refresh();

    ["dragenter", "dragover"].forEach(function (name) {
      zone.addEventListener(name, function (event) {
        event.preventDefault();
        zone.classList.add("is-dragover");
      });
    });
    ["dragleave", "dragend"].forEach(function (name) {
      zone.addEventListener(name, function (event) {
        if (name === "dragleave" && zone.contains(event.relatedTarget)) return;
        zone.classList.remove("is-dragover");
      });
    });
    zone.addEventListener("drop", function (event) {
      event.preventDefault();
      zone.classList.remove("is-dragover");
      if (!input || !event.dataTransfer || !event.dataTransfer.files.length) return;
      input.files = event.dataTransfer.files;
      refresh();
    });
  });

  document.querySelectorAll("form").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      var message = form.getAttribute("data-confirm");
      if (message && !window.confirm(message)) {
        event.preventDefault();
        return;
      }
      if (form.dataset.submitting === "1") {
        event.preventDefault();
        return;
      }
      var button = event.submitter || form.querySelector('button[type="submit"]');
      var busyText = form.getAttribute("data-busy-text");
      if (!busyText && (form.classList.contains("upload-form") ||
                        form.classList.contains("upload-mini"))) {
        busyText = "Subiendo…";
      }
      if (!button || !busyText) return;
      form.dataset.submitting = "1";
      if (button.dataset.originalHtml) {
        button.innerHTML = button.dataset.originalHtml;
      } else {
        button.dataset.originalHtml = button.innerHTML;
      }
      button.disabled = true;
      button.textContent = busyText;
      button.classList.add("is-busy");
    });
  });
})();
