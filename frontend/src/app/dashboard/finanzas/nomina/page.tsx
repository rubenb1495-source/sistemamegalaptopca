"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";

export default function RedirectNomina() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/dashboard/laboral");
  }, [router]);
  return null;
}
