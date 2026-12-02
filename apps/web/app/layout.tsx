import type { Metadata } from "next";
import { Suspense, type ReactNode } from "react";

import "./globals.css";
import { SessionProvider } from "./lib/session";
import { Shell } from "./shell";

export const metadata: Metadata = {
  title: "PN Sentinel",
  description: "Local-first network assessment evidence review",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en">
      <body>
        {/* The session reads ?org=, which is only known in the browser. */}
        <Suspense fallback={<p>Loading…</p>}>
          <SessionProvider>
            <Shell>{children}</Shell>
          </SessionProvider>
        </Suspense>
      </body>
    </html>
  );
}
