# slugify(title)

Turns a title into the last part of a web address.

1. Everything is in lower case.
2. Each run of characters that are not the letters a to z or the digits 0 to 9 becomes one hyphen.
3. There is no hyphen at the start or the end.
4. The result is at most 30 characters. When it is cut, rule 3 still holds.
5. A title with no letters or digits gives "untitled".
