/**
 * Scholarship schemes controller.
 */
(function () {
  const { showToast, apiFetch } = window.SSMS;
  const scholarshipModal = new bootstrap.Modal(document.getElementById("scholarshipModal"));

  document.getElementById("btnAddScholarship").addEventListener("click", () => {
    document.getElementById("scholarshipForm").reset();
    scholarshipModal.show();
  });

  document.getElementById("scholarshipForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const data = await apiFetch("/api/scholarships", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          scholarship_name: document.getElementById("schName").value.trim(),
          scholarship_category: document.getElementById("schCategory").value.trim(),
          scholarship_description: document.getElementById("schDesc").value.trim(),
        }),
      });
      scholarshipModal.hide();
      showToast(data.message, "success");
      document.getElementById("scholarshipForm").reset();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });
})();
