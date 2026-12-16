import Link from "next/link";
import { redirect } from "next/navigation";

import { AuthForm } from "@/features/auth/auth-form";
import { createSupabaseServerClient } from "@/lib/supabase/server";

export default async function LoginPage() {
  const supabase = await createSupabaseServerClient();
  const { data } = await supabase.auth.getUser();
  if (data.user) {
    redirect("/workspaces");
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col items-center justify-center gap-6 px-6 py-16">
      <div className="text-center">
        <h1 className="text-3xl font-semibold tracking-tight">DocuMind AI</h1>
        <p className="mt-2 text-slate-600">
          Sign in to manage isolated workspaces and document intelligence.
        </p>
      </div>
      <AuthForm />
      <p>
        <Link href="/" className="text-sm text-slate-600 underline">
          Back to home
        </Link>
      </p>
    </main>
  );
}
