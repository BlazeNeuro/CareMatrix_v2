import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";

import { HospitalSessionProvider } from "@/lib/hospital-session";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "MediLink | Hospital Resource & Emergency Network",
  description:
    "Real-time inter-hospital emergency request broadcast and response dashboard.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        <HospitalSessionProvider>{children}</HospitalSessionProvider>
      </body>
    </html>
  );
}
