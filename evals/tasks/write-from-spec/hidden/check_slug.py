from slug import slugify

assert slugify("Hello, World!") == "hello-world"
assert slugify("  10 tips -- for 2027 ") == "10-tips-for-2027"
assert slugify("?!") == "untitled"
assert slugify("") == "untitled"
assert slugify("abcdefghij abcdefghij abcdefgh ij") == "abcdefghij-abcdefghij-abcdefgh"
assert slugify("abcdefghij abcdefghij abcdefg hij") == "abcdefghij-abcdefghij-abcdefg"
