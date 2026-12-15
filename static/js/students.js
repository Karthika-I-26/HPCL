/**
 * Scholarship schemes controller.
 */
(function () {
  const { showToast, apiFetch, escapeHtml } = window.SSMS;
  const scholarshipModal = new bootstrap.Modal(document.getElementById("scholarshipModal"));
  const scholarshipForm = document.getElementById("scholarshipForm");
  const scholarshipTableBody = document.getElementById("scholarshipTableBody");

  function scholarshipRowHtml(scholarship) {
    const scholarshipId = escapeHtml(scholarship.scholarship_id);
    const scholarshipName = escapeHtml(scholarship.scholarship_name);
    return `
      <tr data-scholarship-id="${scholarshipId}">
        <td class="fw-semibold">${scholarshipName}</td>
        <td>${escapeHtml(scholarship.scholarship_category)}</td>
        <td>${escapeHtml(scholarship.scholarship_description || "—")}</td>
        <td>
          <div class="d-flex gap-1">
            <button type="button" class="btn btn-outline-primary btn-sm" data-scheme-action="edit" data-scheme-id="${scholarshipId}" aria-label="Edit ${scholarshipName}">
              <i class="bi bi-pencil-square"></i> Edit
            </button>
            <button type="button" class="btn btn-outline-danger btn-sm" data-scheme-action="delete" data-scheme-id="${scholarshipId}" aria-label="Delete ${scholarshipName}">
              <i class="bi bi-trash"></i> Delete
            </button>
          </div>
        </td>
      </tr>
    `;
  }

  function updateScholarshipCount() {
    const rows = [...scholarshipTableBody.querySelectorAll("[data-scholarship-id]")];
    rows.sort((left, right) =>
      left.cells[0].textContent.localeCompare(right.cells[0].textContent)
    );
    rows.forEach((row) => scholarshipTableBody.appendChild(row));
    document.getElementById("scholarshipCount").textContent = rows.length;

    const emptyRow = document.getElementById("emptyScholarshipsRow");
    if (rows.length === 0 && !emptyRow) {
      scholarshipTableBody.innerHTML =
        '<tr id="emptyScholarshipsRow"><td colspan="4" class="text-center text-muted py-4">No scholarship schemes have been added yet.</td></tr>';
    } else if (rows.length && emptyRow) {
      emptyRow.remove();
    }
  }

  function displayScholarship(scholarship) {
    const existing = scholarshipTableBody.querySelector(
      `[data-scholarship-id="${scholarship.scholarship_id}"]`
    );
    if (existing) {
      existing.outerHTML = scholarshipRowHtml(scholarship);
    } else {
      const emptyRow = document.getElementById("emptyScholarshipsRow");
      if (emptyRow) emptyRow.remove();
      scholarshipTableBody.insertAdjacentHTML("beforeend", scholarshipRowHtml(scholarship));
    }
    updateScholarshipCount();
  }

  document.getElementById("btnAddScholarship").addEventListener("click", () => {
    scholarshipForm.reset();
    document.getElementById("scholarshipId").value = "";
    document.getElementById("scholarshipModalTitle").textContent = "Add Scholarship Scheme";
    document.getElementById("saveScholarshipButton").textContent = "Add Scheme";
    scholarshipModal.show();
  });

  scholarshipForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const scholarshipId = document.getElementById("scholarshipId").value;
    try {
      const endpoint = scholarshipId
        ? `/api/scholarships/${scholarshipId}`
        : "/api/scholarships";
      const data = await apiFetch(endpoint, {
        method: scholarshipId ? "PUT" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          scholarship_name: document.getElementById("schName").value.trim(),
          scholarship_category: document.getElementById("schCategory").value.trim(),
          scholarship_description: document.getElementById("schDesc").value.trim(),
        }),
      });
      scholarshipModal.hide();
      showToast(data.message, "success");
      displayScholarship(data.scholarship);
      scholarshipForm.reset();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  scholarshipTableBody.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-scheme-action]");
    if (!button) return;

    const scholarshipId = button.dataset.schemeId;
    const row = scholarshipTableBody.querySelector(
      `[data-scholarship-id="${scholarshipId}"]`
    );
    if (!row) return;

    if (button.dataset.schemeAction === "edit") {
      document.getElementById("scholarshipId").value = scholarshipId;
      document.getElementById("schName").value = row.cells[0].textContent.trim();
      document.getElementById("schCategory").value = row.cells[1].textContent.trim();
      document.getElementById("schDesc").value =
        row.cells[2].textContent.trim() === "—" ? "" : row.cells[2].textContent.trim();
      document.getElementById("scholarshipModalTitle").textContent = "Edit Scholarship Scheme";
      document.getElementById("saveScholarshipButton").textContent = "Save Changes";
      scholarshipModal.show();
      return;
    }

    if (button.dataset.schemeAction !== "delete") return;
    const scholarshipName = row.cells[0].textContent.trim();
    if (!window.confirm(`Delete the "${scholarshipName}" scheme? Schemes used by applications cannot be deleted.`)) {
      return;
    }

    button.disabled = true;
    try {
      const result = await apiFetch(`/api/scholarships/${scholarshipId}`, {
        method: "DELETE",
      });
      row.remove();
      updateScholarshipCount();
      showToast(result.message, "success");
    } catch (err) {
      showToast(err.message, "danger");
      button.disabled = false;
    }
  });
})();
