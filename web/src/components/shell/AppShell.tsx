"use client"

// The frame of every page, in the manner of VS Code and Cursor: a title bar (logo, pages, a line of
// insights, the assistant button), the page with the assistant panel beside it, and a status bar.
// Below 1024 px the pages and the assistant open as sheets from the title bar.
import { Menu } from "lucide-react"
import Link from "next/link"
import { useEffect } from "react"
import { AgentChat, AgentProvider, AgentTitle } from "@/components/AgentChat"
import { Drawer, DrawerBody, DrawerContent, DrawerHeader, DrawerTitle } from "@/components/Drawer"
import { Logo } from "@/components/Logo"
import { Mascot } from "@/components/Mascot"
import { Tooltip } from "@/components/Tooltip"
import { AgentPanel } from "@/components/shell/AgentPanel"
import { DataStatus, LangSwitch, SessionLinks, SessionTabs, ThemeButton } from "@/components/shell/Nav"
import { StatusBar } from "@/components/shell/StatusBar"
import { Ticker } from "@/components/shell/Ticker"
import { useI18n } from "@/lib/i18n"
import { LayoutProvider, useLayout, useWide } from "@/lib/layout"
import { cx, focusRing } from "@/lib/utils"

const iconButton = cx("grid size-8 shrink-0 place-items-center rounded-md text-faint transition-colors hover:bg-grid hover:text-ink", focusRing)

function TitleBar() {
  const { t } = useI18n()
  const { chat, toggleChat, setSheet } = useLayout()
  const mod = typeof navigator !== "undefined" && /Mac/.test(navigator.platform) ? "⌘" : "Ctrl+"
  return (
    <header className="flex h-12 min-w-0 items-center gap-2 border-b border-line bg-side px-2 lg:gap-3 lg:pl-4 lg:pr-2">
      <button type="button" aria-label={t("open_menu")} className={cx(iconButton, "lg:hidden")} onClick={() => setSheet("nav")}>
        <Menu className="size-4" aria-hidden="true" />
      </button>
      <Link href="/" className={cx("shrink-0 rounded-md text-ink", focusRing)}>
        <Logo />
      </Link>
      <SessionTabs />
      <Ticker className="mx-1 hidden flex-1 sm:flex lg:mx-2" />
      <span className="flex-1 sm:hidden" />
      <button type="button" aria-label={t("agent_open")} className={cx(iconButton, "lg:hidden")} onClick={() => setSheet("chat")}>
        <Mascot className="size-6" />
      </button>
      <Tooltip content={`${t(chat === "open" ? "agent_close" : "agent_open")}  ${mod}L`} side="bottom" showArrow={false} sideOffset={6} triggerAsChild>
        <button
          type="button"
          aria-expanded={chat === "open"}
          aria-controls="agent-panel"
          onClick={toggleChat}
          className={cx(
            "hidden h-8 shrink-0 items-center gap-2 rounded-lg border pl-1.5 pr-3 text-[13px] font-medium text-ink transition-colors lg:inline-flex",
            chat === "open" ? "border-[var(--acc)] bg-[var(--acc-bg)]" : "border-line bg-raise hover:border-faint",
            focusRing,
          )}
        >
          <Mascot className="size-[22px]" />
          {t("agent_button")}
        </button>
      </Tooltip>
    </header>
  )
}

/** The menu and the assistant as sheets, for the screens too narrow to have them in the frame. */
function Sheets() {
  const { t } = useI18n()
  const { sheet, setSheet } = useLayout()
  const wide = useWide()
  useEffect(() => {
    if (wide) setSheet(null)
  }, [wide, setSheet])
  return (
    <>
      <Drawer open={sheet === "nav"} onOpenChange={(o) => setSheet(o ? "nav" : null)}>
        <DrawerContent className="sm:max-w-xs">
          <DrawerHeader>
            <DrawerTitle>
              <Logo />
            </DrawerTitle>
          </DrawerHeader>
          <DrawerBody>
            <nav aria-label={t("nav_label")} className="flex flex-1 flex-col gap-6">
              <SessionLinks />
              <div className="flex flex-col gap-3 text-xs text-faint">
                <DataStatus />
                <div className="flex items-center justify-between">
                  <LangSwitch />
                  <ThemeButton />
                </div>
              </div>
            </nav>
          </DrawerBody>
        </DrawerContent>
      </Drawer>
      <Drawer open={sheet === "chat"} onOpenChange={(o) => setSheet(o ? "chat" : null)}>
        <DrawerContent className="p-0 sm:max-w-md sm:p-0" aria-describedby={undefined}>
          <div className="px-4 pt-4">
            <DrawerHeader>
              <DrawerTitle>
                <AgentTitle />
              </DrawerTitle>
            </DrawerHeader>
          </div>
          <div className="min-h-0 flex-1">{!wide && <AgentChat />}</div>
        </DrawerContent>
      </Drawer>
    </>
  )
}

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <LayoutProvider>
      <AgentProvider>
        <div className="grid h-dvh grid-rows-[auto_minmax(0,1fr)_auto]">
          <TitleBar />
          <div className="flex min-h-0 min-w-0">
            <main className="min-w-0 flex-1 overflow-y-auto">{children}</main>
            <AgentPanel />
          </div>
          <StatusBar />
        </div>
        <Sheets />
      </AgentProvider>
    </LayoutProvider>
  )
}
