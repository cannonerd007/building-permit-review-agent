import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Seattle SDCI • Building Permit Review Copilot",
  description:
    "Agentic municipal building permit review & zoning compliance dashboard (Detached ADU v1)",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="min-h-screen flex flex-col">{children}</body>
    </html>
  );
}
