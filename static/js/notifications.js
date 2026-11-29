// Chuông thông báo + Modal xem chi tiết cho cả Sinh viên & Đơn vị vận hành
(function () {
  let latestItems = [];

  function tr(key, fallback) {
    return window.EHubI18n && window.EHubI18n.t ? window.EHubI18n.t(key, fallback) : fallback;
  }

  function esc(val) {
    return String(val ?? "").replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function ensureDetailModal() {
    let dialog = document.getElementById("ehubNotifDetailModal");
    if (dialog) return dialog;
    dialog = document.createElement("dialog");
    dialog.id = "ehubNotifDetailModal";
    dialog.className = "ehub-notif-modal";
    dialog.innerHTML =
      '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;">' +
      '  <div><h3 id="ehubNotifModalTitle" style="margin:0;font-size:1.05rem;font-weight:700;"></h3>' +
      '  <div id="ehubNotifModalTime" style="font-size:.78rem;color:var(--color-muted,#64748b);margin-top:2px;"></div></div>' +
      '  <button type="button" id="ehubNotifModalClose" style="border:0;background:transparent;font-size:1.25rem;cursor:pointer;color:inherit;line-height:1;">&times;</button>' +
      "</div>" +
      '<p id="ehubNotifModalSummary" style="margin:12px 0 0;font-size:.9rem;line-height:1.45;"></p>' +
      '<dl id="ehubNotifModalDetails" class="ehub-notif-kv" hidden></dl>' +
      '<div style="display:flex;justify-content:flex-end;margin-top:16px;">' +
      '  <button type="button" id="ehubNotifModalOk" style="border:0;border-radius:999px;padding:7px 18px;font-weight:600;background:var(--color-primary,#16a34a);color:#fff;cursor:pointer;">Đóng</button>' +
      "</div>";
    document.body.appendChild(dialog);
    dialog.querySelector("#ehubNotifModalClose").addEventListener("click", function () {
      dialog.close();
    });
    dialog.querySelector("#ehubNotifModalOk").addEventListener("click", function () {
      dialog.close();
    });
    return dialog;
  }

  function isEn() {
    return ((window.EHubI18n && window.EHubI18n.getLang ? window.EHubI18n.getLang() : document.documentElement.lang) || "vi")
      .toLowerCase()
      .startsWith("en");
  }

  function pickTitle(item) {
    return isEn() ? (item.titleEn || item.title) : item.title;
  }

  function pickSummary(item) {
    return isEn() ? (item.summaryEn || item.summary) : item.summary;
  }

  function pickDetails(item) {
    return isEn() ? (item.detailsEn || item.details) : item.details;
  }

  function openDetail(item) {
    if (!item) return;
    const dialog = ensureDetailModal();
    dialog.querySelector("#ehubNotifModalTitle").textContent = pickTitle(item) || tr("notif.title", "Thông báo");
    dialog.querySelector("#ehubNotifModalTime").textContent = (item.createdAt || "").replace("T", " ");
    dialog.querySelector("#ehubNotifModalSummary").textContent = pickSummary(item) || "";
    dialog.querySelector("#ehubNotifModalOk").textContent = tr("action.close", "Đóng");

    const kv = dialog.querySelector("#ehubNotifModalDetails");
    const rawDetails = pickDetails(item);
    const entries = rawDetails && typeof rawDetails === "object" ? Object.entries(rawDetails) : [];
    if (entries.length) {
      kv.innerHTML = entries
        .map(function (pair) {
          return "<dt>" + esc(pair[0]) + "</dt><dd>" + esc(pair[1]) + "</dd>";
        })
        .join("");
      kv.hidden = false;
    } else {
      kv.innerHTML = "";
      kv.hidden = true;
    }

    if (typeof dialog.showModal === "function") {
      if (!dialog.open) dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }

    if (item.id && !item.isRead) {
      item.isRead = true;
      fetch("/api/notifications/" + encodeURIComponent(item.id) + "/read", { method: "POST" })
        .then(function () { return refresh(); })
        .catch(function () {});
    }
  }

  function renderAll(items, unreadCount) {
    latestItems = Array.isArray(items) ? items : [];
    document.querySelectorAll("[data-notif-badge]").forEach(function (badge) {
      if (unreadCount > 0) {
        badge.textContent = unreadCount > 99 ? "99+" : String(unreadCount);
        badge.hidden = false;
      } else {
        badge.textContent = "0";
        badge.hidden = true;
      }
    });

    document.querySelectorAll("[data-notif-list]").forEach(function (listEl) {
      if (!latestItems.length) {
        listEl.innerHTML = '<div class="ehub-notif-empty">' + esc(tr("notif.empty", "Chưa có thông báo mới.")) + "</div>";
        return;
      }
      listEl.innerHTML = latestItems
        .slice(0, 12)
        .map(function (n, idx) {
          const unreadCls = n.isRead ? "" : " is-unread";
          const timeStr = (n.createdAt || "").slice(11, 16) || (n.createdAt || "").slice(0, 10);
          return (
            '<button type="button" class="ehub-notif-item' + unreadCls + '" data-notif-idx="' + idx + '">' +
            '  <div class="ehub-notif-item-top">' +
            "    <span>" + (n.isRead ? "" : "● ") + esc(pickTitle(n)) + "</span>" +
            '    <span style="font-size:.72rem;font-weight:500;color:var(--color-muted,#64748b);">' + esc(timeStr) + "</span>" +
            "  </div>" +
            '  <div class="ehub-notif-item-msg">' + esc(pickSummary(n)) + "</div>" +
            "</button>"
          );
        })
        .join("");
    });
  }

  async function refresh() {
    if (!document.querySelector("[data-notif-bell]")) return;
    try {
      const res = await fetch("/api/notifications?limit=25");
      if (!res.ok) return;
      const data = await res.json();
      if (!data.ok) return;
      renderAll(data.items || [], Number(data.unreadCount || 0));
    } catch (err) {
      // Bỏ qua lỗi mạng tạm thời
    }
  }

  async function markAllRead() {
    try {
      await fetch("/api/notifications/read-all", { method: "POST" });
      await refresh();
    } catch (err) {}
  }

  document.addEventListener("click", function (ev) {
    const bell = ev.target.closest("[data-notif-bell]");
    if (bell) {
      const root = bell.closest("[data-notif-root]");
      const drop = root && root.querySelector("[data-notif-dropdown]");
      if (drop) {
        const nextHidden = !drop.hidden;
        document.querySelectorAll("[data-notif-dropdown]").forEach(function (d) { d.hidden = true; });
        drop.hidden = nextHidden;
        bell.setAttribute("aria-expanded", String(!nextHidden));
        if (!nextHidden) refresh();
      }
      return;
    }

    const readAllBtn = ev.target.closest("[data-notif-readall]");
    if (readAllBtn) {
      markAllRead();
      return;
    }

    const itemBtn = ev.target.closest("[data-notif-idx]");
    if (itemBtn) {
      const idx = Number(itemBtn.dataset.notifIdx);
      const item = latestItems[idx];
      document.querySelectorAll("[data-notif-dropdown]").forEach(function (d) { d.hidden = true; });
      if (item) openDetail(item);
      return;
    }

    if (!ev.target.closest("[data-notif-root]")) {
      document.querySelectorAll("[data-notif-dropdown]").forEach(function (d) { d.hidden = true; });
    }
  });

  document.addEventListener("ehub:state", refresh);
  document.addEventListener("ehub:langchange", function () {
    const unread = latestItems.filter(function (n) { return !n.isRead; }).length;
    renderAll(latestItems, unread);
  });
  document.addEventListener("DOMContentLoaded", refresh);
  if (document.readyState !== "loading") refresh();

  window.EHubNotif = {
    refresh: refresh,
    openDetail: openDetail,
    markAllRead: markAllRead,
  };
})();
