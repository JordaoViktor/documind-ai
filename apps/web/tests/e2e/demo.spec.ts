import { resolve } from "node:path";

import { expect, test } from "@playwright/test";

const FIXTURE = resolve(__dirname, "../../../../fixtures/synthetic/leave_policy_en.pdf");

test("upload, ask, cite, give feedback, abstain and mobile layout", async ({
  page,
}) => {
  const suffix = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  const email = `e2e-${suffix}@example.com`;
  const password = "e2e-local-password-123";

  await page.goto("/login");
  await page.getByRole("tab", { name: "Create account" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/workspaces$/);
  await expect(page.getByRole("heading", { name: "Workspaces" })).toBeVisible();

  await page.getByLabel("New workspace name").fill(`E2E Workspace ${suffix}`);
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page).toHaveURL(/\/workspaces\/[0-9a-f-]{36}$/);

  // Unsupported upload shows a safe error state.
  await page.getByLabel("Upload PDF, TXT or Markdown").setInputFiles({
    name: "archive.zip",
    mimeType: "application/zip",
    buffer: Buffer.from("PK\u0003\u0004"),
  });
  await expect(
    page.getByText(/Only PDF, TXT and Markdown files are supported/),
  ).toBeVisible();

  await page.getByLabel("Upload PDF, TXT or Markdown").setInputFiles(FIXTURE);
  await expect(page.getByText(/Upload accepted/)).toBeVisible();
  const documentRow = page.getByRole("button", { name: /leave_policy_en/ });
  await expect(documentRow).toContainText("Ready", { timeout: 90_000 });

  await page.getByRole("button", { name: "New conversation" }).click();
  const question = page.getByLabel("Ask a question");
  await expect(question).toBeEnabled();
  await question.fill("How many annual leave days do employees receive?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();

  await expect(page.getByText(/25 days/).first()).toBeVisible({
    timeout: 60_000,
  });
  const sourceChip = page.getByRole("button", { name: "S1 · page 1" });
  await expect(sourceChip).toBeVisible();
  await sourceChip.click();

  const panel = page.getByRole("dialog", { name: "Source S1" });
  await expect(panel).toBeVisible();
  await expect(panel).toContainText("leave_policy_en");
  await expect(panel).toContainText("Page 1");
  await expect(panel).toContainText("25 days");
  await panel.getByRole("button", { name: "Close" }).click();
  await expect(panel).toBeHidden();

  const helpful = page.getByRole("button", { name: "Rate answer helpful" }).first();
  await helpful.click();
  await expect(helpful).toHaveAttribute("aria-pressed", "true");

  // Settings panel shows local model status.
  await page.getByRole("button", { name: "Settings" }).click();
  await expect(page.getByRole("heading", { name: "Local model status" })).toBeVisible();
  await expect(page.getByText(/configured:/i).first()).toBeVisible();

  // Unanswerable question abstains.
  await question.fill("What is the capital of France?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(
    page.getByText(/insufficient evidence/i).first(),
  ).toBeVisible({ timeout: 30_000 });

  // Mobile layout has no horizontal overflow and main controls remain visible.
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("heading", { name: "Chat" })).toBeVisible();
  await expect(page.getByLabel("Ask a question")).toBeVisible();
  const noOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth <= window.innerWidth + 1,
  );
  expect(noOverflow).toBe(true);
});


test("owner can delete a workspace from the workspace page", async ({ page }) => {
  const suffix = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  const email = `e2e-del-${suffix}@example.com`;
  const workspaceName = `Delete Workspace ${suffix}`;

  await page.goto("/login");
  await page.getByRole("tab", { name: "Create account" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("e2e-local-password-123");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/workspaces$/);

  await page.getByLabel("New workspace name").fill(workspaceName);
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page).toHaveURL(/\/workspaces\/[0-9a-f-]{36}$/);

  await page.getByRole("button", { name: "Delete workspace" }).click();
  const dialog = page.getByRole("alertdialog", { name: "Delete workspace?" });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText(workspaceName);
  await page.getByRole("button", { name: "Confirm delete workspace" }).click();

  await expect(page).toHaveURL(/\/workspaces$/);
  await expect(page.getByRole("heading", { name: "Workspaces" })).toBeVisible();
  await expect(page.getByText(workspaceName)).toHaveCount(0);
});
