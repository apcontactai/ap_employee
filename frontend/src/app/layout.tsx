import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { AuthenticatedBoundary, AuthProvider } from "./AuthProvider";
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
  title: "Accounts Payable — AI Employee",
  description: "AI-native accounts payable operations.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        <AuthProvider>
          <AuthenticatedBoundary>{children}</AuthenticatedBoundary>
        </AuthProvider>
      </body>
    </html>
  );
}
