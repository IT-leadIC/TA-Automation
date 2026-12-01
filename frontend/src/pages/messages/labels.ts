export const MESSAGE_STATUS: Record<string, { label: string; color: string }> = {
  draft: { label: "Draft", color: "gray" },
  pending_approval: { label: "Waiting for approval", color: "yellow" },
  rejected: { label: "Returned", color: "orange" },
  queued: { label: "Scheduled", color: "blue" },
  sending: { label: "Sending", color: "blue" },
  sent: { label: "Sent", color: "teal" },
  failed: { label: "Failed", color: "red" },
  cancelled: { label: "Cancelled", color: "gray" },
  logged: { label: "Logged", color: "grape" },
  received: { label: "Reply", color: "cyan" },
};

export const CHANNEL: Record<string, string> = {
  email: "Email", whatsapp: "WhatsApp", linkedin: "LinkedIn", phone: "Phone call",
};

export const PURPOSE: Record<string, string> = {
  outreach: "First contact",
  screening_invite: "Screening call",
  interview_invite: "Interview invitation",
  follow_up: "Follow-up",
  update: "Status update",
  other: "Other",
};
