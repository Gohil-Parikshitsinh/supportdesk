// Scoped inside the widget's Shadow DOM, so none of this can leak out
// to (or be overridden by) the host page's CSS, and vice versa -- the
// isolation requirement from the Phase 3 prompt.
//
// Wave 3 (W3B-006): the green visual style's token spec applied here --
// primary #1F7A5C (hover #165C45), secondary #5B5FC7 (agent-message
// bubble #ECEDF8) -- plain hex, no CSS custom properties, since the
// Shadow DOM boundary above already means nothing here can inherit from
// (or leak into) the dashboard's own `.theme-green` variables, and the
// widget ships as a single small bundle, not sharing a build with
// `web/`. System font stack kept as-is (not Manrope): this is a
// third-party-embedded widget on an arbitrary host page, and loading a
// webfont there costs a network request this budget-constrained (<60KB
// gzipped) bundle has no reason to spend.
export const STYLES = `
:host {
  all: initial;
}
* {
  box-sizing: border-box;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
}
.sd-bubble {
  position: fixed;
  bottom: 20px;
  right: 20px;
  width: 56px;
  height: 56px;
  border-radius: 9999px;
  border: none;
  background: #1f7a5c;
  color: #fff;
  cursor: pointer;
  box-shadow: 0 8px 24px rgba(0,0,0,0.2);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 2147483000;
}
.sd-bubble:hover { background: #165c45; }
.sd-bubble:focus-visible {
  outline: 2px solid #1f7a5c;
  outline-offset: 3px;
}
.sd-bubble svg { width: 26px; height: 26px; }
/* sd-bubble's own "display: flex" above has equal specificity to the
   UA stylesheet's "[hidden] { display: none }", and an author rule wins
   a same-specificity tie against a user-agent one regardless of source
   order -- so setting the hidden property/attribute from main.ts
   (W3B-005, hide the launcher while the panel is open) would otherwise
   silently do nothing without this explicit override. */
.sd-bubble[hidden] { display: none; }

.sd-panel {
  position: fixed;
  bottom: 88px;
  right: 20px;
  width: 340px;
  max-width: calc(100vw - 40px);
  height: 480px;
  max-height: calc(100vh - 120px);
  background: #ffffff;
  border-radius: 12px;
  box-shadow: 0 12px 36px rgba(0,0,0,0.25);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  z-index: 2147483000;
  border: 1px solid #e5e7eb;
  opacity: 0;
  transform: translateY(12px) scale(0.97);
  transition: opacity 160ms ease, transform 160ms ease;
  pointer-events: none;
}
.sd-panel[hidden] { display: none; }
.sd-panel.sd-panel-open {
  opacity: 1;
  transform: translateY(0) scale(1);
  pointer-events: auto;
}
@media (prefers-reduced-motion: reduce) {
  .sd-panel { transition: none; }
}

.sd-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px;
  background: #1f7a5c;
  color: #fff;
}
.sd-header-title { font-size: 14px; font-weight: 600; margin: 0; }
.sd-header-status { font-size: 11px; opacity: 0.85; }
.sd-header-actions { display: flex; gap: 6px; align-items: center; }
.sd-lang-btn, .sd-close-btn {
  background: rgba(255,255,255,0.15);
  border: none;
  color: #fff;
  border-radius: 6px;
  cursor: pointer;
  font-size: 11px;
  padding: 4px 7px;
}
.sd-lang-btn:focus-visible, .sd-close-btn:focus-visible {
  outline: 2px solid #fff;
  outline-offset: 2px;
}

.sd-messages {
  flex: 1;
  overflow-y: auto;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  background: #f4f6f5;
}
.sd-empty { color: #5c6661; font-size: 13px; text-align: center; margin-top: 24px; }
.sd-msg {
  max-width: 85%;
  padding: 8px 10px;
  border-radius: 10px;
  font-size: 13px;
  line-height: 1.4;
  white-space: pre-wrap;
}
.sd-msg-user {
  align-self: flex-end;
  background: #1f7a5c;
  color: #fff;
}
.sd-msg-assistant {
  align-self: flex-start;
  background: #ecedf8;
  color: #1d2421;
  border: 1px solid #dcdef0;
}
.sd-citation {
  display: inline-flex;
  align-items: center;
  margin-top: 6px;
  margin-right: 4px;
  font-size: 10px;
  background: #e7f4ee;
  color: #165c45;
  border-radius: 6px;
  padding: 1px 5px;
}

.sd-typing {
  align-self: flex-start;
  display: flex;
  gap: 3px;
  padding: 10px 12px;
  background: #ecedf8;
  border: 1px solid #dcdef0;
  border-radius: 10px;
}
.sd-typing span {
  width: 6px;
  height: 6px;
  border-radius: 9999px;
  background: #5c6661;
  animation: sd-typing-bounce 1.2s infinite ease-in-out;
}
.sd-typing span:nth-child(2) { animation-delay: 0.15s; }
.sd-typing span:nth-child(3) { animation-delay: 0.3s; }
@keyframes sd-typing-bounce {
  0%, 60%, 100% { transform: translateY(0); opacity: 0.6; }
  30% { transform: translateY(-4px); opacity: 1; }
}
@media (prefers-reduced-motion: reduce) {
  .sd-typing span { animation: none; }
}

.sd-handoff-banner {
  font-size: 11px;
  background: #fff4e5;
  color: #9a4a00;
  padding: 6px 10px;
  text-align: center;
}

.sd-footer {
  display: flex;
  gap: 6px;
  padding: 10px;
  border-top: 1px solid #e6eae8;
  background: #fff;
}
.sd-input {
  flex: 1;
  resize: none;
  border: 1px solid #dce3e0;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 13px;
  font-family: inherit;
  max-height: 72px;
}
.sd-input:focus-visible {
  outline: 2px solid #1f7a5c;
  outline-offset: 1px;
}
.sd-send-btn {
  background: #1f7a5c;
  color: #fff;
  border: none;
  border-radius: 8px;
  padding: 0 14px;
  font-size: 13px;
  cursor: pointer;
}
.sd-send-btn:hover:not(:disabled) { background: #165c45; }
.sd-send-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.sd-send-btn:focus-visible {
  outline: 2px solid #1f7a5c;
  outline-offset: 1px;
}

.sd-powered {
  font-size: 10px;
  color: #5c6661;
  text-align: center;
  padding: 4px 0 8px;
  background: #fff;
}
`
