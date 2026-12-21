export function tools(callback) {
  function tool(name, description, properties) {
    return {
      name,
      label: name,
      description,
      parameters: {
        type: "object",
        properties,
        required: Object.keys(properties),
        additionalProperties: false,
      },
      async execute(_, args) {
        const rows = await callback(name, args);
        return {
          content: [{ type: "text", text: JSON.stringify(rows) }],
          details: {},
        };
      },
    };
  }
  return [
    tool(
      "search_project_documents",
      "Search the current project for evidence.",
      {
        query: { type: "string", minLength: 1, maxLength: 256 },
      },
    ),
    tool(
      "read_document_sections",
      "Read one snapshot chunk by its section_id from evidence.",
      {
        section_id: { type: "string", pattern: "^[0-9]+:[0-9]+:[0-9]+$" },
      },
    ),
  ];
}
