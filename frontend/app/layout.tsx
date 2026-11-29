import type { Metadata } from "next";
import { JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";
import { SolarProvider } from "@solar-icons/react/lib/SolarProvider";

import { TooltipProvider } from "@/components/ui/tooltip";
import { HospitalSessionProvider } from "@/lib/hospital-session";
import "./globals.css";

const plusJakartaSans = Plus_Jakarta_Sans({
  variable: "--font-app-sans",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
});

const jetbrainsMono = JetBrains_Mono({
  variable: "--font-app-mono",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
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
      className={`${plusJakartaSans.variable} ${jetbrainsMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col font-sans">
        <SolarProvider strokeWidth={1.75}>
          <TooltipProvider>
            <HospitalSessionProvider>{children}</HospitalSessionProvider>
          </TooltipProvider>
        </SolarProvider>
      </body>
    </html>
  );
}
