// for + continue：continue 跳到步进语句，a[i] 的下标始终落在 [0, 4]。
int main() {
  int a[5];
  int i;
  for (i = 0; i < 5; i++) {
    if (i == 3) { continue; }
    a[i] = i;      //@ expect: safe
  }
  return 0;
}
