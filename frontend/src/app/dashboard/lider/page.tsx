"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";

export default function RedirectLiderComercial() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/dashboard/lider/cierre-diario");
  }, [router]);
  return null;
}
