import { redirect } from "next/navigation";

import { WorkspacePicker } from "@/features/workspaces/workspace-picker";
import { createSupabaseServerClient } from "@/lib/supabase/server";

export default async function WorkspacesPage() {
  const supabase = await createSupabaseServerClient();
  const { data } = await supabase.auth.getUser();
  if (!data.user) {
    redirect("/login");
  }

  return <WorkspacePicker />;
}
