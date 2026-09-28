export function approvalNoticeCopy(status: string): {
  title: string;
  description: string;
} {
  if (status === "Approved" || status === "Completed") {
    return {
      title: "Human approval completed",
      description: "This invoice has already passed the human-controlled approval step.",
    };
  }
  return {
    title: "Human approval remains required",
    description: "The AP Employee can process and validate invoice information, but consequential approval remains a human-controlled action.",
  };
}
