import { expect, test } from "vitest"
import { apiItem, apiProject, itemHref, projectHref } from "./hrefs"

test("projectHref encodes the name", () =>
  expect(projectHref("a b/c", "board", true)).toBe("/project?name=a%20b%2Fc&view=board&empty=show"))

test("projectHref leaves out what it is not given", () => {
  expect(projectHref("app")).toBe("/project?name=app")
  expect(projectHref("app", "board")).toBe("/project?name=app&view=board")
})

test("itemHref encodes the project", () => expect(itemHref("a&b", 3)).toBe("/item?project=a%26b&n=3"))

test("apiItem encodes the path segment", () => expect(apiItem("a.b-c_d", 3)).toBe("/api/p/a.b-c_d/3"))

test("apiProject encodes a name that needs it", () => expect(apiProject("a b/c")).toBe("/api/p/a%20b%2Fc"))
