// Typed versions of react-redux's hooks: use these instead of useDispatch / useSelector,
// so thunks dispatch without casts and selectors know the shape of the state.
import { useDispatch, useSelector, type TypedUseSelectorHook } from 'react-redux'
import type { AppDispatch, RootState } from './index'

export const useAppDispatch: () => AppDispatch = useDispatch
export const useAppSelector: TypedUseSelectorHook<RootState> = useSelector
