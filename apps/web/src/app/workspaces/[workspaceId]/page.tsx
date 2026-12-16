import { redirect } from "next/navigation";

import { WorkspaceApp } from "@/features/workspace/workspace-app";
import { createSupabaseServerClient } from "@/lib/supabase/server";

export default async function WorkspacePage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const supabase = await createSupabaseServerClient();
  const { data } = await supabase.auth.getUser();
  if (!data.user) {
    redirect("/login");
  }
  const { workspaceId } = await params;
  return <WorkspaceApp workspaceId={workspaceId} />;
}
