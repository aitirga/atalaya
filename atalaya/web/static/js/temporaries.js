// The end is exclusive. Include an explicit offset so travel doesn't shift the window.
export function activeTools(tools, now) {
  return tools.filter(tool => (!tool.start || Date.parse(tool.start) <= now) && now < Date.parse(tool.end));
}

export function toolPath(id) {
  return id ? "temporal/" + id : "temporal";
}
