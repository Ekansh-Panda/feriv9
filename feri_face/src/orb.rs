pub fn paint(ui: &mut egui::Ui, state: &str, t: f32) {
    let (rect, _) = ui.allocate_exact_size(egui::vec2(48.0, 48.0), egui::Sense::hover());
    let c = rect.center();
    let p = ui.painter();
    let cobalt = egui::Color32::from_rgb(46, 91, 255);
    match state {
        "thinking" => {
            for i in 0..3 {
                let a = t * 3.0 + i as f32 * 2.094;
                p.circle_filled(c + egui::vec2(a.cos(), a.sin()) * 16.0, 4.0, cobalt);
            }
        }
        "speaking" => {
            for i in 0..5 {
                let h = 8.0 + ((t * 6.0 + i as f32).sin().abs()) * 14.0;
                p.rect_filled(
                    egui::Rect::from_center_size(
                        egui::pos2(c.x - 20.0 + i as f32 * 10.0, c.y),
                        egui::vec2(4.0, h),
                    ),
                    2.0,
                    cobalt,
                );
            }
        }
        _ => {
            let r = 14.0 + (t * 1.5).sin() * 2.0;
            p.circle_filled(c, r, egui::Color32::from_rgba_unmultiplied(46, 91, 255, 60));
            p.circle_filled(c, r * 0.6, cobalt);
        }
    }
}
