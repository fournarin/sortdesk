"use client"

// The right-hand agent panel: the height of the page, folds away (Cmd/Ctrl+L), and its left edge can be dragged
// to change the width. On narrow screens the same content opens as a sheet (see AppShell).
import { PanelRightClose } from "lucide-react"
import { useRef } from "react"
import { AgentChat, AgentTitle } from "@/components/AgentChat"
import { useI18n } from "@/lib/i18n"
import { useLayout, useWide } from "@/lib/layout"
import { CHAT_MAX, CHAT_MIN } from "@/lib/layout-script"

function ResizeHandle() {
  const { t } = useI18n()
  const { chatWidth, setChatWidth } = useLayout()
  const dragging = useRef(false)
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={t("agent_resize")}
      aria-valuemin={CHAT_MIN}
      aria-valuemax={CHAT_MAX}
      aria-valuenow={chatWidth}
      tabIndex={0}
      className="absolute inset-y-0 -left-1 z-10 w-2 cursor-col-resize touch-none transition-colors hover:bg-[var(--acc-bg)] focus-visible:bg-[var(--acc-bg)] focus-visible:outline-none"
      onPointerDown={(e) => {
        dragging.current = true
        e.currentTarget.setPointerCapture(e.pointerId)
        document.documentElement.classList.add("select-none")
      }}
      // the panel is on the right, so its width is what is left of the window right of the pointer
      onPointerMove={(e) => dragging.current && setChatWidth(window.innerWidth - e.clientX, false)}
      onPointerUp={(e) => {
        dragging.current = false
        document.documentElement.classList.remove("select-none")
        setChatWidth(window.innerWidth - e.clientX, true)
      }}
      onKeyDown={(e) => {
        if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return
        e.preventDefault()
        setChatWidth(chatWidth + (e.key === "ArrowLeft" ? 24 : -24), true)
      }}
    />
  )
}

export function AgentPanel() {
  const { t } = useI18n()
  const { toggleChat } = useLayout()
  const wide = useWide()
  return (
    <aside
      id="agent-panel"
      aria-label={t("agent_title")}
      style={{ width: "var(--chat-w)", maxWidth: "50vw" }}
      className="chat-panel relative hidden shrink-0 border-l border-line bg-side lg:block"
    >
      <ResizeHandle />
      <div className="flex h-full flex-col">
        <div className="flex h-12 shrink-0 items-center justify-between border-b border-line pl-4 pr-2">
          <AgentTitle />
          <button
            type="button"
            aria-label={t("agent_close")}
            onClick={toggleChat}
            className="grid size-8 place-items-center rounded-md text-faint transition-colors hover:bg-grid hover:text-ink"
          >
            <PanelRightClose className="size-4" aria-hidden="true" />
          </button>
        </div>
        <div className="min-h-0 flex-1">{wide && <AgentChat />}</div>
      </div>
    </aside>
  )
}
