import type { Metadata, Viewport } from "next";
import { Plus_Jakarta_Sans } from "next/font/google";
import BannerStaging from "@/components/BannerStaging";
import SplashMarca from "@/components/SplashMarca";
import { MARCA_MEGALAPTOP } from "@/config/brand";
import { ProveedorSesion } from "@/contexto/SesionContexto";
import "./globals.css";

const plusJakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  weight: ["300", "400", "500", "700"],
  variable: "--font-plus-jakarta",
  display: "swap",
});

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: MARCA_MEGALAPTOP.colores.primario,
};

export const metadata: Metadata = {
  title: MARCA_MEGALAPTOP.tituloApp,
  description: `Sistema administrativo centralizado de ${MARCA_MEGALAPTOP.razonSocial}.`,
  manifest: "/manifest.json",
  appleWebApp: {
    capable: true,
    statusBarStyle: "default",
    title: MARCA_MEGALAPTOP.nombreCorto,
  },
  icons: {
    icon: [
      { url: "/icons/favicon.png", type: "image/png" },
      { url: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
    ],
    shortcut: "/icons/favicon.png",
    apple: [{ url: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }],
  },
};

export default function DisenoRaiz({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="es" className={plusJakarta.variable}>
      <body className="font-sans antialiased min-h-screen text-brand-ink">
        <BannerStaging />
        <SplashMarca />
        <ProveedorSesion>{children}</ProveedorSesion>
      </body>
    </html>
  );
}
