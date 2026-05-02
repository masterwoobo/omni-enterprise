import type { Metadata } from "next";
import { AuthProvider } from "@/lib/auth";
import Shell from "@/components/Shell";
import "./globals.css";

export const metadata: Metadata = {
  title: "Omni",
  description: "Enterprise knowledge OS",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen">
        <AuthProvider>
          <Shell>{children}</Shell>
        </AuthProvider>
      </body>
    </html>
  );
}
