import gsap from 'gsap';
import { useGSAP } from '@gsap/react';
import { DrawSVGPlugin } from 'gsap/DrawSVGPlugin';
import { Flip } from 'gsap/Flip';
import { SplitText } from 'gsap/SplitText';
import { Draggable } from 'gsap/Draggable';
import { CustomEase } from 'gsap/CustomEase';
import { CustomWiggle } from 'gsap/CustomWiggle';

gsap.registerPlugin(
  useGSAP,
  DrawSVGPlugin,
  Flip,
  SplitText,
  Draggable,
  CustomEase,
  CustomWiggle
);

CustomWiggle.create('prismAlertWiggle', { wiggles: 4, type: 'easeOut' });

export { gsap, useGSAP, DrawSVGPlugin, Flip, SplitText, Draggable, CustomEase, CustomWiggle };
