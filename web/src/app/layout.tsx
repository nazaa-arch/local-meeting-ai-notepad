import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Local Meeting AI Notepad",
  description:
    "Bot-free, local-first private meeting notepad with SQLite FTS5 search and BYOK summarization.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
