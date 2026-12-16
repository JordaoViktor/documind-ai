import Link from "next/link";

export default function HomePage() {
  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col justify-center gap-4 px-6 py-16">
      <h1 className="text-3xl font-semibold tracking-tight">DocuMind AI</h1>
      <p className="text-slate-600">
        Local-first document intelligence. Sign in to manage isolated workspaces.
      </p>
      <Link
        href="/login"
        className="w-fit rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white"
      >
        Go to sign in
      </Link>
    </main>
  );
}
