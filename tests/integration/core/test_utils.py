# coding=utf-8
from django.test import TestCase
from django.test.utils import override_settings

from oscar.core import utils


# pylint: disable=unused-argument
def sluggish(value, allow_unicode=False):
    return value.upper()


class TestSlugify(TestCase):
    def test_default_unicode_to_ascii(self):
        self.assertEqual("konig-der-straxdfe", utils.slugify("König der Straße"))
        self.assertEqual("not-fancy", utils.slugify("Not fancy"))
        self.assertEqual("u4e01u4e02-u4e03u4e04u4e05", utils.slugify("丁丂 七丄丅"))

    @override_settings(OSCAR_SLUG_ALLOW_UNICODE=True)
    def test_allow_unicode(self):
        self.assertEqual("könig-der-straße", utils.slugify("König der Straße"))
        self.assertEqual("丁丂-七丄丅", utils.slugify("丁丂 七丄丅"))
        self.assertEqual("not-fancy", utils.slugify("Not fancy"))

    @override_settings(OSCAR_SLUG_FUNCTION="tests.integration.core.test_utils.sluggish")
    def test_custom_slugifier(self):
        self.assertEqual("HAM AND EGGS", utils.slugify("Ham and eggs"))

    @override_settings(OSCAR_SLUG_MAP={"c++": "cpp"})
    def test_uses_custom_mappings(self):
        self.assertEqual("cpp", utils.slugify("c++"))

    @override_settings(OSCAR_SLUG_BLACKLIST=["the"])
    def test_uses_blacklist(self):
        self.assertEqual("bible", utils.slugify("The Bible"))

    @override_settings(OSCAR_SLUG_BLACKLIST=["the", "a"])
    def test_blacklist_removes_whole_words_only(self):
        self.assertEqual("red-bathe-room", utils.slugify("The red bathe room"))
        self.assertEqual("banana-split", utils.slugify("Banana split"))
        self.assertEqual("big-apple-pie", utils.slugify("big apple pie"))
        self.assertEqual("path-to-sea", utils.slugify("path to the sea"))

    @override_settings(OSCAR_SLUG_BLACKLIST=["of-the", "sci-fi"])
    def test_blacklist_removes_hyphenated_entries(self):
        self.assertEqual("lord-rings", utils.slugify("lord of the rings"))
        self.assertEqual("books", utils.slugify("sci-fi books"))
        self.assertEqual("books-on", utils.slugify("books on sci-fi"))
        self.assertEqual("x", utils.slugify("of the of the x"))
        self.assertEqual("kind-of-theory", utils.slugify("kind of theory"))
        self.assertEqual("sci-fi", utils.slugify("sci-fi"))

    @override_settings(OSCAR_SLUG_BLACKLIST=["the"])
    def test_blacklist_removes_adjacent_words(self):
        self.assertEqual("book", utils.slugify("the the book the the"))

    @override_settings(OSCAR_SLUG_BLACKLIST=["the", "of-the"])
    def test_blacklist_entries_apply_in_listed_order(self):
        self.assertEqual("lord-of-rings", utils.slugify("lord of the rings"))

    @override_settings(OSCAR_SLUG_BLACKLIST=["the", "bible"])
    def test_uses_blacklist_doesnt_reduce_to_nothing(self):
        self.assertEqual("bible", utils.slugify("The Bible"))
