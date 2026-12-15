import unittest
from pathlib import Path


SOURCE = Path("main.py").read_text(encoding="utf-8")


class ProductPackageRegressionTests(unittest.TestCase):
    def test_recipe_defaults_and_ingredient_units_are_explicit(self):
        system = SOURCE[SOURCE.index("SYSTEM_PROMPT ="):SOURCE.index("MENU_KEYBOARD =")]
        self.assertIn("3–4 порции", system)
        self.assertIn("граммах/килограммах", system)
        self.assertIn("миллилитрах/литрах", system)
        self.assertIn("не используй ложки, пачки, упаковки", system)
        self.assertIn("если пользователь назвал другое количество порций", system.lower())

    def test_cleanup_cards_are_task_first_and_do_not_force_products(self):
        cards = SOURCE[SOURCE.index("CHAOS_ZONE_CARDS ="):SOURCE.index("async def start_chaos_flow")]
        system = SOURCE[SOURCE.index("SYSTEM_PROMPT ="):SOURCE.index("MENU_KEYBOARD =")]
        self.assertNotIn("Mystik", SOURCE)
        self.assertNotIn("Инволвер", SOURCE)
        self.assertIn("сначала дай конкретный пошаговый план", system)
        self.assertIn("Не называй бренды, пасты, диски, файберы, швабры", system)
        self.assertIn("не три хром и деликатные поверхности абразивом", cards)
        self.assertIn("CHAOS_PRODUCT_CARD", SOURCE)

    def test_games_are_ready_to_play_balanced_and_spoiler_safe(self):
        start = SOURCE.index("async def generate_kids_activity_async(")
        end = SOURCE.index("async def generate_kids_activity_with_timeout(", start)
        prompt = SOURCE[start:end]
        for phrase in (
            "мини-квиз",
            "вопрос на эрудицию",
            "загадка с подвохом",
            "задача на внимание",
            "шифр или код",
            "«правда или вымысел»",
            "не чаще одного раза на шесть разных карточек",
            "не проси маму или ребёнка придумывать",
            "короткий сценарий для мамы",
            "подсказки должны быть точными",
            "не раскрывай ответ рядом с ним",
        ):
            self.assertIn(phrase, prompt.lower())
        self.assertIn("💡 Спойлер / Ответ для мамы", prompt)
        self.assertIn("в мини-квизе должно быть ровно четыре варианта ответа A–Г", SOURCE)
        self.assertIn("kids_joint_activity_fallback(ages)", SOURCE)
        self.assertIn("семейный раунд на два уровня", SOURCE.lower())

    def test_suitable_button_accepts_text_and_photo_and_uses_saved_profile(self):
        keyboard = SOURCE[SOURCE.index("def radiance_menu_keyboard"):SOURCE.index("RADIANCE_LOCKED_CARDS =")]
        self.assertIn('text="🛍️ Что мне подойдёт?"', keyboard)
        self.assertIn('callback_data="radiance:suitable:start"', keyboard)
        profile = SOURCE[SOURCE.index("def load_radiance_profile_sync"):SOURCE.index("def radiance_suitable_prompt")]
        self.assertIn("load_radiance_palette_sync", profile)
        self.assertIn("public.care_orders", profile)
        self.assertIn("return profile or None", profile)
        prompt = SOURCE[SOURCE.index("def radiance_suitable_prompt"):SOURCE.index("def analyze_radiance_suitable_sync")]
        self.assertIn("любого бренда", prompt)
        self.assertIn("СОХРАНЁННЫЙ ПРОФИЛЬ НЕ НАЙДЕН", prompt)
        self.assertIn("Дай общий разбор", prompt)
        self.assertIn("бесплатно", prompt)
        self.assertIn('radiance_states[user_id] = "waiting_for_suitable"', SOURCE)
        self.assertIn('radiance_states.get(user_id) == "waiting_for_suitable"', SOURCE)
        self.assertIn("image_bytes=image_bytes", SOURCE)
        self.assertIn("item_text=prompt", SOURCE)
        self.assertIn("bool(profile and profile.get(", SOURCE)
        self.assertIn("if not has_palette", SOURCE)


if __name__ == "__main__":
    unittest.main()
