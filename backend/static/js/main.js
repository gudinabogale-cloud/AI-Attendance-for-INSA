/**
 * AI Attendance System — Supplementary JS (main.js)
 * JIT / INSA ECE Department
 * ====================================================
 * This file contains ONLY functions NOT already defined
 * in the inline <script> block of index.html:
 *   - Landing camera live feed helpers
 *   - Liveness UI updater
 *   - landingTakeAttendance (overrides inline version
 *     with enhanced liveness + sector logic if needed)
 *
 * IMPORTANT: 'use strict' is intentionally removed to
 * prevent duplicate-declaration errors with inline script.
 */

/* ── expose helpers so inline onclick attributes work ── */
window.updateLivenessUI = function(lv, barId) {
  barId = barId || 'livenessBar';
  const bar = document.querySelector('#' + barId);
  if (!bar) return;
  bar.style.display = 'flex';
  if (!lv || lv.live === null) {
    bar.className = 'checking';
    bar.innerHTML = '<span>🔍</span><span>' + (lv ? lv.reason : 'Checking…') + '</span>';
  } else if (lv.live === true) {
    bar.className = 'live';
    bar.innerHTML = '<span>✅</span><span>Live person verified</span>';
  } else {
    bar.className = 'spoofed';
    bar.innerHTML = '<span>🚫</span><span>Photo/screen detected</span>';
  }
};
