// 守卫保证 x + y ∈ [0, 9]，但区间域不会用 x + y <= 9 去收紧 x、y。
int main(int x, int y) {
  int a[10];
  if (x >= 0 && y >= 0 && x + y <= 9) {
    a[x + y] = 1;    //@ expect: safe
  }
  return 0;
}
