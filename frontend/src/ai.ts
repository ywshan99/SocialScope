export type Kind='ocr'|'transcription'
export interface Config {
  enabled:boolean;device:string;language:string;threshold:number;threads:number;min_free_mb:number
}
export interface Provider {
  kind:Kind;name:string;version:string;devices:string[];ready:boolean;config:Config
}
export interface Run {
  id:number;model:string;kind:Kind;version:string;filename:string;device:string|null
  created_at:string;message:string;state:string;attempt:number;locked:boolean
}
export interface Evidence {
  id:number;text:string;warning:boolean;note:string|null;output_id:number|null;input_sha:string
  locator:{x:number;y:number;width:number;height:number;image_width:number;image_height:number;frame_ms:number|null;score:number;start_ms:number;end_ms:number}
}
export interface Detail extends Run {
  media_id:number;account_id:number;subject_id:number;source_sha:string;external_id:string|null
  expires_at:string|null;completed_at:string;config:Config;evidence:Evidence[]
}
export const title=(kind:string)=>kind==='ocr'?'文字识别':'语音转写'
export function seconds(ms:number){return (ms/1000).toFixed(2)+' 秒'}

