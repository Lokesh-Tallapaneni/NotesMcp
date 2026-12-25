/* Settings › Data: the app version and updates, and uninstalling the desktop app. */
(function () {
  "use strict";
  var NM = window.NM;
  var esc = NM.esc;

  function updateBody(d) {
    if (!d.packaged) {
      return '<p class="muted">Version ' + esc(d.current) + ". This copy is updated by installing a newer version of the package, not from here.</p>";
    }
    var checked = d.checked_at ? " Last checked " + esc(NM.ago(d.checked_at)) + "." : "";
    var state;
    if (d.downloaded) state = "<p>Version <b>" + esc(d.version) + "</b> is ready. NotesMCP closes, installs it and opens again.</p>";
    else if (d.refused) state = '<p class="due-over" role="alert">Version ' + esc(d.version) + " was downloaded but not installed: " + esc(d.refused) + ". It was deleted; NotesMCP checks again tomorrow.</p>";
    else if (d.error) state = '<p class="meta">Could not check for updates: ' + esc(d.error) + ". NotesMCP tries again later.</p>";
    else state = d.checked_at ? '<p class="meta">This is the newest version.</p>' : "";
    var action = d.downloaded
      ? '<button type="button" class="btn primary" data-update-install>Install and restart</button>'
      : '<button type="button" class="btn" data-update-check>Check now</button>';
    return '<p class="muted">Version ' + esc(d.current) + "." + checked + " Every update is checked against NotesMCP's signed list of release files before it is installed.</p>" +
      state + '<div class="hstack wrap u-mt-12">' + action + "</div>";
  }

  function uninstallBody(d) {
    var data = d.can_delete_data
      ? '<p class="muted u-mb-12">Removes the program from this computer. Your notes and settings stay unless you tick the box, so installing NotesMCP again brings them back.</p>' +
        '<label class="hstack"><input type="checkbox" data-uninstall-data> Also delete my notes and settings</label>'
      : '<p class="muted u-mb-12">Removes the program from the computer NotesMCP runs on. Your notes and settings stay, so installing NotesMCP again brings them back; deleting them is only possible on that computer.</p>';
    return data +
      '<div class="hstack wrap u-mt-12"><button type="button" class="btn danger" data-uninstall>Uninstall NotesMCP</button></div>';
  }

  /* The panels for the Data tab; the uninstall one only in the desktop app. */
  function panels(d) {
    var html = '<section class="panel set-card" id="updates-panel" aria-labelledby="h-updates"><div class="set-pad"><h3 class="h2" id="h-updates">Updates</h3><div class="update-body" data-update-body>' + updateBody(d) + "</div></div></section>";
    if (d.can_uninstall) html += '<section class="panel set-card" id="uninstall-panel" aria-labelledby="h-uninstall"><div class="set-pad"><h3 class="h2" id="h-uninstall">Uninstall NotesMCP</h3><div>' + uninstallBody(d) + "</div></div></section>";
    return html;
  }

  function closing(message) {
    document.getElementById("uninstall-panel").innerHTML = '<div class="set-pad"><h3 class="h2">Uninstall NotesMCP</h3><p role="status">' + esc(message) + "</p></div>";
  }

  /* Where the files are deleted from, so the person sees a custom folder before agreeing. */
  function folderList(folders) {
    if (!folders || !folders.length) return "";
    return '<p class="meta">NotesMCP\u2019s own files are deleted from:</p><ul class="uninstall-folders">' +
      folders.map(function (f) { return "<li>" + esc(f) + "</li>"; }).join("") +
      '</ul><p class="meta u-mb-12">Anything else in these folders stays.</p>';
  }

  function askToUninstall(dlg, deleteData, count, folders) {
    var title = deleteData ? "Uninstall NotesMCP and delete " + (count === 1 ? "1 local item" : count + " local items") + " for good?" : "Uninstall NotesMCP?";
    var body = deleteData
      ? "Your notes, tasks, records, attachments, keys and settings on this computer are deleted. Items from your sources stay in those services. This cannot be undone."
      : "The program is removed. Your notes and settings stay on this computer.";
    var typed = deleteData ? '<label class="s-fae00db"><span>Type <b>' + count + '</b> to confirm</span><input class="field" id="uninstall-type" inputmode="numeric" autocomplete="off"></label>' : "";
    dlg.innerHTML = '<h2 class="h2 u-dialog-title" id="uninstall-dialog-h">' + esc(title) + '</h2><p class="meta u-my-8-12">' + esc(body) + "</p>" + (deleteData ? folderList(folders) : "") + typed +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-uninstall-cancel>Cancel</button><button type="button" class="btn danger" data-uninstall-go' + (deleteData ? " disabled" : "") + ">" + (deleteData ? "Uninstall and delete" : "Uninstall") + "</button></div>";
    var go = dlg.querySelector("[data-uninstall-go]");
    var input = dlg.querySelector("#uninstall-type");
    if (input) input.addEventListener("input", function () { go.disabled = this.value.trim() !== String(count); });
    dlg.querySelector("[data-uninstall-cancel]").addEventListener("click", function () { dlg.close(); });
    go.addEventListener("click", function () {
      go.disabled = true;
      NM.server.settings.uninstall(deleteData, deleteData ? count : null).then(function () {
        dlg.close();
        closing("Uninstalling. NotesMCP closes now.");
      }).catch(function (err) { go.disabled = false; dlg.close(); NM.toast(err.message); });
    });
    dlg.showModal();
    (input || go).focus();
  }

  // Listeners go on the panels painted just now, so a repaint never stacks a second handler.
  function wire(pane, d, reload) {
    var body = pane.querySelector("[data-update-body]");
    function onClick(e) {
      var check = e.target.closest("[data-update-check]");
      if (check) {
        check.disabled = true;
        check.textContent = "Checking";
        NM.server.settings.checkUpdate().then(function (fresh) {
          body.innerHTML = updateBody(fresh);
          if (!fresh.version && !fresh.error) NM.toast("NotesMCP " + fresh.current + " is the newest version");
        }).catch(function (err) { check.disabled = false; check.textContent = "Check now"; NM.toast(err.message); });
        return;
      }
      var install = e.target.closest("[data-update-install]");
      if (install) {
        install.disabled = true;
        install.textContent = "Installing";
        NM.server.settings.installUpdate().then(function () {
          body.innerHTML = '<p role="status">Installing ' + esc(d.version || "") + ". NotesMCP closes and opens again.</p>";
          return new Promise(function (ok) { setTimeout(ok, 3000); });
        }).then(function () { return NM.waitForServer(240); }).then(function () { location.reload(); }).catch(function (err) {
          install.disabled = false;
          install.textContent = "Install and restart";
          NM.toast(err.message);
          reload();
        });
        return;
      }
      if (e.target.closest("[data-uninstall]")) {
        var box = pane.querySelector("[data-uninstall-data]");
        var deleteData = !!(box && box.checked);
        var dlg = document.getElementById("uninstall-dialog");
        if (!deleteData) { askToUninstall(dlg, false, 0); return; }
        // The server names how many local items would go; that count is what must be typed.
        NM.server.settings.uninstall(true, null).catch(function (err) {
          if (err.code === "confirm_required") askToUninstall(dlg, true, err.details.items, err.details.folders);
          else NM.toast(err.message);
        });
      }
    }
    ["#updates-panel", "#uninstall-panel"].forEach(function (sel) {
      var panel = pane.querySelector(sel);
      if (panel) panel.addEventListener("click", onClick);
    });
  }

  NM.appUpdate = { panels: panels, wire: wire };
})();
