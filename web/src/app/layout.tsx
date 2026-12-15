import type { Metadata } from "next"
import { ThemeProvider } from "next-themes"
import { Noto_Sans_Thai } from "next/font/google"
import "./globals.css"

import { AppShell } from "@/components/shell/AppShell"
import { AsOfProvider } from "@/lib/as-of"
import { OverviewProvider } from "@/lib/use-overview"
import { I18nProvider } from "@/lib/i18n"
import { layoutScript } from "@/lib/layout-script"

// One family for both scripts: Noto Sans Thai carries Latin letters too, so a mixed line keeps one weight and size
const thai = Noto_Sans_Thai({ subsets: ["thai", "latin"], display: "swap", variable: "--font-thai" })

export const metadata: Metadata = {
  title: "sortdesk",
  description: "Sort center shift desk, simulated data",
  openGraph: {
    title: "sortdesk",
    description: "Know which truck will miss, why, and who to move. All data is simulated.",
  },
}

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="th" suppressHydrationWarning className={thai.variable}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: layoutScript }} />
      </head>
      <body className="font-sans antialiased selection:bg-accent-100 selection:text-accent-950" suppressHydrationWarning>
        <ThemeProvider defaultTheme="system" attribute="class">
          <I18nProvider>
            <AsOfProvider>
              <OverviewProvider>
                <AppShell>{children}</AppShell>
              </OverviewProvider>
            </AsOfProvider>
          </I18nProvider>
        </ThemeProvider>
      </body>
    </html>
  )
}
