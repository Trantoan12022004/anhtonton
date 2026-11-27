export interface StudioSettings {
  capcut_cache_dir: string;
  capcut_cache_exists: boolean;
  updated_at: string;
}

export interface ColorFilterItem {
  id: number;
  name: string;
  slug: string;
  source_type: "capcut_cache" | "custom" | "builtin" | string;
  capcut_effect_id: string | null;
  category: string | null;
  is_vip_tag: boolean;
  lut_cube_path: string;
  lut_size: number;
  cover_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface CapcutScanResult {
  capcut_cache_dir: string;
  scanned_effect_dirs: number;
  matched_capcut_filters: number;
  imported_new: number;
  updated_existing: number;
  skipped_non_lut: number;
  message: string;
  filters: ColorFilterItem[];
}
