(function () {
  const { escapeHtml } = window.SSMS;
  const tableBody = document.getElementById("collegeApplicationsTableBody");
  const updatedLabel = document.getElementById("college-dashboard-updated");
  const columns = [
    "sr_no",
    "location",
    "college",
    "student_name",
    "course",
    "year",
    "community",
    "community_certificate_attached",
    "income",
    "income_certificate_attached",
    "percentage_grade",
    "bank_name",
    "bank_branch",
    "account_no",
    "ifsc_code",
    "mobile_number",
  ];

  function renderStatusCounts(counts) {
    const statuses = ["approved", "rejected", "correction_required"];
    const maxCount = Math.max(1, ...statuses.map((status) => counts[status] || 0));
    statuses.forEach((status) => {
      const count = counts[status] || 0;
      document.getElementById(`status-count-${status}`).textContent = count;
      const progress = document.getElementById(`status-bar-${status}`).parentElement;
      progress.setAttribute("aria-valuemax", maxCount);
      progress.setAttribute("aria-valuenow", count);
      document.getElementById(`status-bar-${status}`).style.width =
        `${(count / maxCount) * 100}%`;
    });
  }

  function renderApplications(applications) {
    if (!applications.length) {
      tableBody.innerHTML =
        '<tr><td colspan="17" class="text-center text-muted py-4">No applications found for this college.</td></tr>';
      return;
    }

    tableBody.innerHTML = applications.map((application) => {
      const values = columns.map((column) =>
        `<td>${escapeHtml(application[column] ?? "")}</td>`
      );
      values.push(
        `<td><span class="badge text-bg-light border">${escapeHtml(application.application_status)}</span></td>`
      );
      return `<tr>${values.join("")}</tr>`;
    }).join("");
  }

  async function refreshApplications() {
    try {
      const response = await fetch("/api/college/applications", {
        headers: { Accept: "application/json" },
      });
      if (!response.ok) {
        throw new Error(`Could not refresh applications (${response.status}).`);
      }
      const payload = await response.json();
      renderApplications(payload.applications);
      renderStatusCounts(payload.status_counts);
      updatedLabel.textContent = `Updated ${new Date().toLocaleTimeString()}`;
    } catch (error) {
      tableBody.innerHTML =
        '<tr><td colspan="17" class="text-center text-danger py-4">Unable to load applications. Refresh the page to try again.</td></tr>';
      updatedLabel.textContent = error.message;
    }
  }

  refreshApplications();
  window.setInterval(refreshApplications, 15000);
})();
